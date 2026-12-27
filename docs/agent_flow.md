# Voice AI Agent — LangGraph Flow Diagram

> Auto-generated directly from `src/graph/workflow.py` (`compiled.get_graph().draw_mermaid()`).

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	calling_agent(calling_agent)
	detail_agent(detail_agent)
	rag_qa_node(rag_qa_node)
	decision_agent(decision_agent)
	human_handoff_node(human_handoff_node)
	persist_node(persist_node)
	__end__([<p>__end__</p>]):::last
	__start__ --> calling_agent;
	calling_agent -.-> decision_agent;
	calling_agent -.-> detail_agent;
	decision_agent -.-> human_handoff_node;
	decision_agent -.-> persist_node;
	detail_agent -.-> decision_agent;
	detail_agent -.-> rag_qa_node;
	human_handoff_node --> persist_node;
	rag_qa_node --> decision_agent;
	persist_node --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
