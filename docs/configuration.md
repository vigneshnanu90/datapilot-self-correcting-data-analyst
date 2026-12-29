# Configuration

Settings are read from `.env` or the environment. `.env` is ignored by Git. No value is sent to the browser.

| Name | Meaning | Empty |
|---|---|---|
| `POSTGRES_PASSWORD` | Your own choice for the local database container | The container does not start |
| `POSTGRES_PORT` | Local database port | 55440 |
| `DATABASE_URL` | Address of another PostgreSQL server | The local container is used |
| `DATA_DIR` | Folder for uploads and results | `.datapilot/data` in your user profile |
| `ALLOWED_HOSTS` | Host names, separated by commas | localhost and 127.0.0.1 |
| `ALLOWED_ORIGINS` | Extra browser origins that may write | None |
| `MODEL_MODE` | `disabled` or `live` | disabled |
| `ALLOW_PAID_CALLS` | `yes` confirms that calls cost money | No calls |
| `OPENAI_API_KEY` | Key for the OpenAI API | No calls |
| `OPENAI_MODEL` | Model name. It must support structured outputs in the Responses API | No calls |
| `PRICE_INPUT_PER_MILLION` | USD for one million input tokens | No calls |
| `PRICE_OUTPUT_PER_MILLION` | USD for one million output tokens | No calls |

## Spending limits

Before each call the highest possible price is reserved in the database. A call that could pass USD 0.25 for one analysis or USD 5 in total is not made. The limits are set in `backend/app/ai/budget.py`. They depend on correct prices, so check the provider's price page. Deleting data does not reset the total. Calls are never repeated automatically.
