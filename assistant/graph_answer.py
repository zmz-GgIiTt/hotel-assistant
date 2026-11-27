"""Resolve hotel questions from current graph evidence and validated citations."""

from assistant.knowledge import normalize


FACET_TERMS = {
    "floor": ("哪层", "几层", "哪一层", "哪楼", "几楼", "哪一楼", "在哪", "哪里", "楼层", "位置"),
    "hours": ("几点", "什么时候", "何时", "多晚", "营业", "时间", "时段", "供应到"),
}
MAX_PASSAGES = 6


def conflict_in_facts(rows):
    facts = {}
    for row in rows:
        if row["fact"] is not None:
            key = row["entity_id"], row["facet"], row["slot"]
            previous = facts.setdefault(key, row["fact"])
            if previous != row["fact"]:
                return True
    return False


class GraphAnswer:
    def __init__(self, search, grounding):
        self.search = search
        self.grounding = grounding

    def answer(self, question, *, resident, scope=None):
        candidates = self.search.retrieve(question, resident=resident, allow_lexical_only=True, scope=scope)
        seed_ids = [row["chunk_id"] for row in candidates]
        rows = self.search.store.expand_evidence(
            self.search.hotel_id, seed_ids, resident=resident, scope=scope,
        )
        if not rows or conflict_in_facts(rows):
            return "", []

        by_id = {row["chunk_id"]: row for row in rows}
        fact_rows = [row for row in rows if row["facet"] in FACET_TERMS]
        requested = {facet for facet, terms in FACET_TERMS.items() if any(term in question for term in terms)}
        fallback = self.fallback_ids(question, candidates, by_id, fact_rows, requested)
        if fact_rows and requested and not fallback:
            return "", []

        ids = list(dict.fromkeys([*fallback, *seed_ids, *by_id]))
        passages = [by_id[chunk_id] for chunk_id in ids if chunk_id in by_id][:MAX_PASSAGES]
        chosen = self.grounding.select_evidence(question, passages)
        if chosen is None:
            chosen = [row["chunk_id"] for row in passages if row["chunk_id"] in fallback]
        if chosen and fact_rows and requested:
            covered = {row["facet"] for row in fact_rows if row["chunk_id"] in chosen}
            if not requested <= covered:
                return "", []
        sources = [by_id[chunk_id] for chunk_id in chosen]
        return "\n\n".join(row["content"] for row in sources), sources

    @staticmethod
    def fallback_ids(question, candidates, by_id, facts, requested):
        if not facts:
            return [row["chunk_id"] for row in candidates if row["chunk_id"] in by_id]
        available = {row["facet"] for row in facts}
        if not requested:
            topic = normalize(question)
            if any(topic == normalize(term)
                   for row in candidates for term in [row["title"], *(row["aliases"] or [])]):
                requested = available
        if not requested <= available:
            return []
        return list(dict.fromkeys(
            row["chunk_id"] for facet in FACET_TERMS for row in facts
            if facet in requested and row["facet"] == facet
        ))
