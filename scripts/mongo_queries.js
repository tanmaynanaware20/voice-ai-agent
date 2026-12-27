// ==============================================================================
// Required MongoDB Demo Queries
// Usage: mongosh "mongodb://localhost:27017/voice_agent" scripts/mongo_queries.js
// ==============================================================================

print("=== 1. One Sample Call Transcript Document ===");
const sampleTranscript = db.call_transcripts.findOne({}, { _id: 0 });
printjson(sampleTranscript);

print("\n=== 2. REQUIRED QUERY: All Cases Sent to a Human ===");
const humanCases = db.agent_decision_logs
  .find(
    { needs_human: true },
    {
      _id: 0,
      visit_id: 1,
      customer_id: 1,
      test_case: 1,
      final_action: 1,
      escalation_priority: 1,
      escalation_reason: 1,
      decision_reason: 1,
      rag_used: 1,
      rag_grounded: 1,
      created_at: 1,
    }
  )
  .sort({ escalation_priority_rank: 1, created_at: 1 })
  .toArray();
printjson(humanCases);

print("\n=== 3. Collection Counts ===");
print("call_transcripts:   " + db.call_transcripts.countDocuments());
print("extracted_json:     " + db.extracted_json.countDocuments());
print("agent_decision_logs:" + db.agent_decision_logs.countDocuments());
