// The hotel scope is part of every identity except the Hotel node itself.
CREATE CONSTRAINT hotel_assistant_hotel_key IF NOT EXISTS
FOR (n:Hotel) REQUIRE n.hotel_id IS UNIQUE;
CREATE CONSTRAINT hotel_assistant_facility_key IF NOT EXISTS
FOR (n:Facility) REQUIRE (n.hotel_id, n.entity_id) IS UNIQUE;
CREATE CONSTRAINT hotel_assistant_floor_key IF NOT EXISTS
FOR (n:Floor) REQUIRE (n.hotel_id, n.entity_id) IS UNIQUE;
CREATE CONSTRAINT hotel_assistant_hours_key IF NOT EXISTS
FOR (n:ServiceHours) REQUIRE (n.hotel_id, n.entity_id) IS UNIQUE;
CREATE CONSTRAINT hotel_assistant_policy_key IF NOT EXISTS
FOR (n:Policy) REQUIRE (n.hotel_id, n.entity_id) IS UNIQUE;
CREATE CONSTRAINT hotel_assistant_document_key IF NOT EXISTS
FOR (n:Document) REQUIRE (n.hotel_id, n.document_id, n.version) IS UNIQUE;
CREATE CONSTRAINT hotel_assistant_chunk_key IF NOT EXISTS
FOR (n:Chunk) REQUIRE (n.hotel_id, n.chunk_id) IS UNIQUE;
