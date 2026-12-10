"""Check Vertex AI + Langfuse in one go:  uv run python scripts/check_tracing.py

1. Confirms the Langfuse keys are valid (auth_check).
2. Makes one tiny Gemini call through the same Model class the app uses.
3. Waits for the trace to upload; then look for 'tracing_check' in the Langfuse dashboard.
"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pydantic import BaseModel
import agents

class Pong(BaseModel):
    reply: str

if not agents.tracing_enabled(): sys.exit('LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not found (check .env in the project root).')
import os
from importlib.metadata import version, PackageNotFoundError
try: print('langfuse SDK:', version('langfuse'))
except PackageNotFoundError: sys.exit('langfuse package missing: run  uv sync --extra tracing')
print('Langfuse host:', os.getenv('LANGFUSE_HOST', '(default)'))
try:
    from langfuse import Langfuse
    print('Langfuse keys valid:', Langfuse().auth_check())
except Exception as e: print('Langfuse auth check skipped:', type(e).__name__, str(e)[:120])
m = agents.Model(); m.session = 'tracing-check'
print('Gemini says:', m.call('tracing_check', Pong, 'Reply with the single word pong.', {'ping': True}, agent='check').reply)
print('Tokens:', m.trace[-1])
import litellm; print('LiteLLM callbacks:', litellm.success_callback)
time.sleep(8)
print('Done. Open the Langfuse dashboard → Traces and look for "tracing_check".')
