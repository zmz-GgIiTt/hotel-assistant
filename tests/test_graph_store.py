"""Tests for opening and probing the configured Neo4j connection."""

import os
import unittest
from unittest.mock import Mock, patch

from neo4j import RoutingControl
from neo4j.exceptions import AuthError

from assistant.graph_store import GraphStore, GraphStoreError


SETTINGS = {
    "HOTEL_NEO4J_URI": "bolt://127.0.0.1:7687",
    "HOTEL_NEO4J_USERNAME": "neo4j",
    "HOTEL_NEO4J_PASSWORD": "fixture-password",
    "HOTEL_NEO4J_DATABASE": "neo4j",
}


class GraphStoreConnectionTest(unittest.TestCase):
    @patch("assistant.graph_store.GraphDatabase.driver")
    def test_probe_uses_configured_database_and_closes_the_driver(self, create_driver):
        driver = create_driver.return_value
        driver.execute_query.return_value = Mock(records=[{"ok": 1}])
        with patch.dict(os.environ, SETTINGS, clear=True):
            with GraphStore.from_environment() as store:
                store.check_connection()
        self.assertEqual(create_driver.call_args.args, (SETTINGS["HOTEL_NEO4J_URI"],))
        self.assertEqual(
            create_driver.call_args.kwargs["auth"],
            (SETTINGS["HOTEL_NEO4J_USERNAME"], SETTINGS["HOTEL_NEO4J_PASSWORD"]),
        )
        driver.execute_query.assert_called_once_with(
            "RETURN 1 AS ok", parameters_=None,
            database_=SETTINGS["HOTEL_NEO4J_DATABASE"], routing_=RoutingControl.READ
        )
        driver.close.assert_called_once_with()

    @patch("assistant.graph_store.GraphDatabase.driver")
    def test_missing_config_is_reported_by_key(self, create_driver):
        with patch.dict(os.environ, {**SETTINGS, "HOTEL_NEO4J_PASSWORD": ""}, clear=True):
            with self.assertRaisesRegex(GraphStoreError, "HOTEL_NEO4J_PASSWORD"):
                GraphStore.from_environment()
        create_driver.assert_not_called()

    def test_authentication_error_omits_original_details(self):
        driver = Mock()
        driver.execute_query.side_effect = AuthError("fixture-password")
        with self.assertRaisesRegex(GraphStoreError, "认证失败") as caught:
            GraphStore(driver, "neo4j").check_connection()
        self.assertNotIn(SETTINGS["HOTEL_NEO4J_PASSWORD"], str(caught.exception))

    def test_demo_import_does_not_use_an_existing_non_demo_hotel(self):
        driver = Mock()
        driver.execute_query.return_value = Mock(records=[])
        with self.assertRaisesRegex(GraphStoreError, "目标酒店 ID"):
            GraphStore(driver, "neo4j").import_demo()
        arguments = driver.execute_query.call_args.kwargs
        self.assertEqual(arguments["parameters_"]["hotel"]["id"], "demo-qingdao")
        self.assertEqual(arguments["routing_"], RoutingControl.WRITE)
