# Architecture

```mermaid
flowchart LR
  U[Browser: Courtside] -->|CSV and question| A[FastAPI]
  A -->|events| U
  A --> D[(PostgreSQL)]
  A --> F[Private files]
  subgraph W[Microsoft Agent Framework workflow]
    P[Planner] --> C[Coder] --> E[Executor] --> R[Reviewer]
    E -->|error| C
    R -->|rejected| C
  end
  A --> W
  P & C & R --> M[OpenAI API]
  E --> S[Docker sandbox]
  E --> V[Independent calculation]
```

Planner, Coder and Reviewer are model-backed agents. The Executor is code. It runs `analysis.py` in a new container and compares every value with a second calculation that uses decimal arithmetic and shares no code with the script.

The [workflow](../backend/app/ai/workflow.py) counts all four roles together and stops at 12 messages. Approval on message 12 is valid. An error or rejection on message 12 fails the run.

A value is accepted only with the right metric, group, period, unit and denominator. Rankings, shared ranks and chart data are checked in the same way. An open finding overrules an approval by the Reviewer model and returns the work to the Coder. The answer text and the charts in the report are created by trusted code from the checked values. The downloaded `analysis.py` calculates the same values from your CSV and draws its own charts.

Each message and its event are saved in one transaction. The browser reads saved events, so reconnecting and restarting the playback never calls a model.

## Choices that differ from the assignment

- Microsoft Agent Framework replaces AutoGen, whose maintainers recommend it as the successor. Routing with a shared limit, error repair and rejection is built with its workflow engine.
- React replaces Streamlit, because the approved interface is written in React.
