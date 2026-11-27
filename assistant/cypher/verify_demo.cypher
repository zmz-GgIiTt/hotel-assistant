MATCH (:Hotel {hotel_id: $hotel_id, demo: true})-[:HAS_FACILITY]->(facility:Facility {
    hotel_id: $hotel_id, entity_id: $facility_id
})
MATCH (facility)-[location:LOCATED_ON]->(floor:Floor {hotel_id: $hotel_id})
MATCH (facility)-[schedule:HAS_HOURS]->(hours:ServiceHours {hotel_id: $hotel_id})
MATCH (floor_doc:Document {hotel_id: $hotel_id, active: true, visibility: "public"})
    -[:HAS_CHUNK]->(floor_chunk:Chunk {hotel_id: $hotel_id, visibility: "public"})
MATCH (hours_doc:Document {hotel_id: $hotel_id, active: true, visibility: "public"})
    -[:HAS_CHUNK]->(hours_chunk:Chunk {hotel_id: $hotel_id, visibility: "public"})
WHERE floor_chunk.chunk_id = location.source_chunk_id
  AND hours_chunk.chunk_id = schedule.source_chunk_id
RETURN facility.name AS facility, floor.name AS floor,
       hours.opens_at AS opens_at, hours.closes_at AS closes_at,
       [
           {id: floor_chunk.chunk_id, title: floor_chunk.title, document: floor_doc.title,
            version: floor_doc.version, content: floor_chunk.content},
           {id: hours_chunk.chunk_id, title: hours_chunk.title, document: hours_doc.title,
            version: hours_doc.version, content: hours_chunk.content}
       ] AS sources
