"""Neo4j connection and queries for the hotel knowledge graph."""

import os
import sys
from pathlib import Path

from neo4j import GraphDatabase, RoutingControl
from neo4j.exceptions import AuthError, ConfigurationError, DriverError, Neo4jError

from backend.config import load_local_config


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

    def check_connection(self):
        try:
            result = self.driver.execute_query(
                "RETURN 1 AS ok",
                database_=self.database,
                routing_=RoutingControl.READ,
            )
        except AuthError:
            raise GraphStoreError("Neo4j 认证失败，请核对用户名和密码。") from None
        except Neo4jError:
            raise GraphStoreError("Neo4j 查询失败，请核对数据库名及该用户的访问权限。") from None
        except DriverError:
            raise GraphStoreError("Neo4j 连接失败，请检查 Desktop 实例及 Bolt 地址。") from None
        if len(result.records) != 1 or result.records[0].get("ok") != 1:
            raise GraphStoreError("Neo4j 连接检查返回了意外结果。")


def main():
    load_local_config(Path(__file__).resolve().parents[1] / ".env")
    try:
        with GraphStore.from_environment() as store:
            store.check_connection()
    except GraphStoreError as error:
        print(error, file=sys.stderr)
        return 1
    print("Neo4j Python 驱动连接通过，ok = 1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
