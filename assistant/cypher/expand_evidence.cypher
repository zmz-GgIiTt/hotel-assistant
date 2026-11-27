UNWIND $chunk_ids AS id
MATCH (hotel:Hotel {hotel_id: $hotel_id})
MATCH (seed_doc:Document {hotel_id: $hotel_id, active: true})-[:HAS_CHUNK]->
    (seed:Chunk {hotel_id: $hotel_id, chunk_id: id})
WHERE seed.visibility IN $visibilities AND seed_doc.visibility = seed.visibility
  AND ((seed_doc[$publication_key_property] IS NULL AND NOT seed_doc.document_id IN $replaced_documents)
       OR seed_doc[$publication_key_property] IN $publication_keys)
CALL (hotel, seed) {
    RETURN seed.chunk_id AS source_id, null AS facet, null AS entity_id,
           null AS slot, null AS fact
    UNION ALL
    MATCH (hotel)-[:HAS_FACILITY]->(facility:Facility {hotel_id: $hotel_id})<-[:MENTIONS]-(seed)
    MATCH (facility)-[relation:LOCATED_ON]->(floor:Floor {hotel_id: $hotel_id})
    RETURN relation.source_chunk_id AS source_id, "floor" AS facet, facility.entity_id AS entity_id,
           "" AS slot, [floor.name] AS fact
    UNION ALL
    MATCH (hotel)-[:HAS_FACILITY]->(facility:Facility {hotel_id: $hotel_id})<-[:MENTIONS]-(seed)
    MATCH (facility)-[relation:HAS_HOURS]->(hours:ServiceHours {hotel_id: $hotel_id})
    RETURN relation.source_chunk_id AS source_id, "hours" AS facet, facility.entity_id AS entity_id,
           hours.name AS slot, [hours.opens_at, hours.closes_at] AS fact
    UNION ALL
    MATCH (hotel)-[relation:HAS_POLICY]->(policy:Policy {hotel_id: $hotel_id})<-[:MENTIONS]-(seed)
    RETURN relation.source_chunk_id AS source_id, "policy" AS facet, policy.entity_id AS entity_id,
           "" AS slot, null AS fact
}
MATCH (document:Document {hotel_id: $hotel_id, active: true})-[:HAS_CHUNK]->
    (source:Chunk {hotel_id: $hotel_id, chunk_id: source_id})
WHERE source.visibility IN $visibilities AND document.visibility = source.visibility
  AND ((document[$publication_key_property] IS NULL AND NOT document.document_id IN $replaced_documents)
       OR document[$publication_key_property] IN $publication_keys)
RETURN DISTINCT facet, entity_id, slot, fact, source.chunk_id AS chunk_id,
       source.title AS title, source.content AS content,
       document.document_id AS document_id, document.title AS document,
       document.version AS version, document.published_at.epochSeconds AS updated_at
ORDER BY chunk_id, facet, entity_id, slot
