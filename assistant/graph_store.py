"""Neo4j connection and queries for the hotel knowledge graph."""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from neo4j import GraphDatabase, RoutingControl
from neo4j.exceptions import AuthError, ConfigurationError, DriverError, Neo4jError

from backend.config import load_local_config


GRAPH_DIRECTORY = Path(__file__).with_name("cypher")
DEMO_HOTEL_ID = "demo-qingdao"


def publication_parameters(scope):
    return {
        "publication_key_property": "publication_key",
        **(scope or {"publication_keys": [], "replaced_documents": []}),
    }


class GraphStoreError(RuntimeError):
    """A graph configuration or connectivity failure safe to show to operators."""


class GraphStore:
    def __init__(self, driver, database):
        self.driver = driver
        self.database = database

    @classmethod
    def from_environment(cls):
        keys = (
            "HOTEL_NEO4J_URI",
            "HOTEL_NEO4J_USERNAME",
            "HOTEL_NEO4J_PASSWORD",
            "HOTEL_NEO4J_DATABASE",
        )
        values = [os.environ.get(key, "") for key in keys]
        missing = [key for key, value in zip(keys, values) if not value.strip()]
        if missing:
            raise GraphStoreError("请填写 Neo4j 配置项 " + ", ".join(missing))
        uri, username, password, database = values
        try:
            driver = GraphDatabase.driver(
                uri.strip(),
                auth=(username.strip(), password),
                connection_timeout=5,
                connection_acquisition_timeout=8,
                max_transaction_retry_time=3,
            )
        except (ConfigurationError, ValueError):
            raise GraphStoreError("Neo4j 连接地址或驱动配置有误。") from None
        return cls(driver, database.strip())

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.driver.close()

    def run(self, query, parameters=None, *, routing=RoutingControl.READ):
        try:
            result = self.driver.execute_query(
                query, parameters_=parameters, database_=self.database, routing_=routing
            )
        except AuthError:
            raise GraphStoreError("Neo4j 认证失败，请核对用户名和密码。") from None
        except Neo4jError as error:
            code = error.code or ""
            if code.endswith(".DatabaseNotFound") or code.endswith(".Forbidden"):
                raise GraphStoreError("Neo4j 数据库不存在或当前用户缺少权限。") from None
            if re.fullmatch(r"Neo[.][A-Za-z.]+", code):
                raise GraphStoreError("Neo4j 操作失败（" + code + "）。") from None
            raise GraphStoreError("Neo4j 操作失败，请查看 Desktop 的实例日志。") from None
        except DriverError:
            raise GraphStoreError("Neo4j 连接失败，请检查 Desktop 实例及 Bolt 地址。") from None
        return result.records

    def check_connection(self):
        records = self.run("RETURN 1 AS ok")
        if len(records) != 1 or records[0].get("ok") != 1:
            raise GraphStoreError("Neo4j 连接检查返回了意外结果。")

    def expand_evidence(self, hotel_id, chunk_ids, *, resident, scope=None):
        if not chunk_ids:
            return []
        statement = (GRAPH_DIRECTORY / "expand_evidence.cypher").read_text(encoding="utf-8")
        return self.run(statement, {
            "hotel_id": hotel_id,
            "chunk_ids": chunk_ids,
            "visibilities": ["public", "resident"] if resident else ["public"],
            **publication_parameters(scope),
        })

    def initialize_schema(self):
        script = (GRAPH_DIRECTORY / "001_schema.cypher").read_text(encoding="utf-8")
        statements = [item.strip() for item in script.split(";") if item.strip()]
        for statement in statements:
            self.run(statement, routing=RoutingControl.WRITE)
        return len(statements)

    def import_demo(self):
        fixture = json.loads((GRAPH_DIRECTORY / "hotel_demo.json").read_text(encoding="utf-8"))
        self.initialize_schema()
        statement = (GRAPH_DIRECTORY / "import_demo.cypher").read_text(encoding="utf-8")
        records = self.run(statement, fixture, routing=RoutingControl.WRITE)
        if len(records) != 1 or records[0].get("hotel_id") != DEMO_HOTEL_ID:
            raise GraphStoreError("演示图未导入，目标酒店 ID 已用于其他数据。")

    def verify_demo(self):
        statement = (GRAPH_DIRECTORY / "verify_demo.cypher").read_text(encoding="utf-8")
        parameters = {"hotel_id": DEMO_HOTEL_ID, "facility_id": "breakfast-restaurant"}
        records = self.run(statement, parameters)
        if len(records) != 1 or len(records[0]["sources"]) != 2:
            raise GraphStoreError("演示图缺少早餐事实或来源，请先导入演示资料。")
        counts = self.run(
            """
            MATCH (node {hotel_id: $hotel_id})
            WITH count(node) AS nodes
            OPTIONAL MATCH ({hotel_id: $hotel_id})-[relation]->({hotel_id: $hotel_id})
            RETURN nodes, count(relation) AS relationships
            """,
            {"hotel_id": DEMO_HOTEL_ID},
        )
        return {**dict(records[0]), **dict(counts[0])}


def main():
    parser = argparse.ArgumentParser(description="连接和检查酒店知识图谱")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--init-schema", action="store_true", help="创建知识图谱约束")
    actions.add_argument("--import-demo", action="store_true", help="导入演示酒店资料")
    actions.add_argument("--verify-demo", action="store_true", help="查询演示酒店的早餐时间和楼层")
    args = parser.parse_args()
    load_local_config(Path(__file__).resolve().parents[1] / ".env")
    try:
        with GraphStore.from_environment() as store:
            if args.init_schema:
                count = store.initialize_schema()
                print(f"知识图约束初始化通过，执行 {count} 条语句")
            elif args.import_demo:
                store.import_demo()
                print("演示酒店知识资料已导入")
            elif args.verify_demo:
                print(json.dumps(store.verify_demo(), ensure_ascii=False, indent=2))
            else:
                store.check_connection()
                print("Neo4j Python 驱动连接通过，ok = 1")
    except GraphStoreError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
