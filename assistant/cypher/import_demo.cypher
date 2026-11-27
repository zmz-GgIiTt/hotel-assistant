MERGE (hotel:Hotel {hotel_id: $hotel.id})
ON CREATE SET hotel.name = $hotel.name, hotel.demo = true
WITH hotel WHERE hotel.demo = true
CALL (hotel) {
    UNWIND $documents AS item
    MERGE (document:Document {
        hotel_id: hotel.hotel_id, document_id: item.id, version: item.version
    })
    ON CREATE SET document.title = item.title,
                  document.visibility = item.visibility,
                  document.published_at = datetime(item.published_at),
                  document.active = true
    UNWIND item.chunks AS part
    MERGE (chunk:Chunk {hotel_id: hotel.hotel_id, chunk_id: part.id})
    ON CREATE SET chunk.title = part.title, chunk.content = part.content,
                  chunk.aliases = part.aliases, chunk.position = part.position,
                  chunk.visibility = item.visibility
    MERGE (document)-[:HAS_CHUNK]->(chunk)
}
CALL (hotel) {
    UNWIND $floors AS item
    MERGE (floor:Floor {hotel_id: hotel.hotel_id, entity_id: item.id})
    ON CREATE SET floor.name = item.name
}
CALL (hotel) {
    UNWIND $hours AS item
    MERGE (service:ServiceHours {hotel_id: hotel.hotel_id, entity_id: item.id})
    ON CREATE SET service.name = item.name, service.opens_at = item.opens_at,
                  service.closes_at = item.closes_at
}
CALL (hotel) {
    UNWIND $facilities AS item
    MATCH (floor:Floor {hotel_id: hotel.hotel_id, entity_id: item.floor_id})
    MATCH (hour:ServiceHours {hotel_id: hotel.hotel_id, entity_id: item.hours_id})
    MATCH (location_source:Chunk {hotel_id: hotel.hotel_id, chunk_id: item.floor_source})
    MATCH (hours_source:Chunk {hotel_id: hotel.hotel_id, chunk_id: item.hours_source})
    MERGE (facility:Facility {hotel_id: hotel.hotel_id, entity_id: item.id})
    ON CREATE SET facility.name = item.name, facility.aliases = item.aliases
    MERGE (hotel)-[:HAS_FACILITY]->(facility)
    MERGE (facility)-[:LOCATED_ON {source_chunk_id: item.floor_source}]->(floor)
    MERGE (facility)-[:HAS_HOURS {source_chunk_id: item.hours_source}]->(hour)
    MERGE (location_source)-[:MENTIONS]->(facility)
    MERGE (hours_source)-[:MENTIONS]->(facility)
    MERGE (hours_source)-[:MENTIONS]->(hour)
}
CALL (hotel) {
    UNWIND $policies AS item
    MATCH (source:Chunk {hotel_id: hotel.hotel_id, chunk_id: item.source})
    MERGE (policy:Policy {hotel_id: hotel.hotel_id, entity_id: item.id})
    ON CREATE SET policy.name = item.name
    MERGE (hotel)-[:HAS_POLICY {source_chunk_id: item.source}]->(policy)
    MERGE (source)-[:MENTIONS]->(policy)
}
RETURN hotel.hotel_id AS hotel_id
