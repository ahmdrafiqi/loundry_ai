from fastapi import FastAPI, HTTPException, status

from app.ollama_client import (
    OllamaConfigurationError,
    OllamaIntentClient,
    OllamaResponseError,
    OllamaUnavailable,
)
from app.schemas import IntentRequest, IntentResult


app = FastAPI(title="Laundry Local AI Intent Service", version="0.1.0")


@app.post("/intent", response_model=IntentResult)
async def extract_intent(payload: IntentRequest) -> IntentResult:
    try:
        return await OllamaIntentClient().classify(payload.message)
    except OllamaConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Local AI model is not configured",
        ) from exc
    except OllamaUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Local Ollama service is unavailable",
        ) from exc
    except OllamaResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Local AI returned an invalid intent response",
        ) from exc
