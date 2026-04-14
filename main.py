"""
main.py
FastAPI backend for the CRISai single-page app.
"""

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from chatbot import chat
from config import GROQ_API_KEY, PERSONAS
from embedder import collection_doc_count
from store import (
    authenticate_user,
    build_app_state,
    create_body_log,
    create_chat_message,
    create_meal_scan,
    create_session,
    create_user,
    delete_session,
    get_user_by_session,
    init_db,
    list_recent_chat_history,
    save_profile,
    save_selected_trainer,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="CRISai", docs_url=None, redoc_url=None)
init_db()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


class SignupRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=6, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=6, max_length=200)


class ProfileRequest(BaseModel):
    name: str = Field(default="", max_length=80)
    age: str = Field(default="", max_length=12)
    weight: str = Field(default="", max_length=12)
    height: str = Field(default="", max_length=12)
    goal: str = Field(default="", max_length=80)
    experience: str = Field(default="", max_length=40)
    frequency: str = Field(default="", max_length=40)
    dietaryRestrictions: str = Field(default="", max_length=200)
    injuries: str = Field(default="", max_length=400)
    completed: bool = False


class TrainerSelectionRequest(BaseModel):
    trainerId: str = Field(..., min_length=1, max_length=80)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list)


class MealScanRequest(BaseModel):
    id: str | None = Field(default=None, max_length=120)
    date: str | None = Field(default=None, max_length=60)
    mealTime: str = Field(..., min_length=1, max_length=40)
    description: str = Field(..., min_length=2, max_length=600)
    fileName: str = Field(default="", max_length=240)
    calories: int = Field(..., ge=0, le=10000)
    protein: int = Field(..., ge=0, le=1000)
    carbs: int = Field(..., ge=0, le=1000)
    fat: int = Field(..., ge=0, le=1000)
    comment: str = Field(default="", max_length=600)


class BodyLogRequest(BaseModel):
    id: str | None = Field(default=None, max_length=120)
    date: str | None = Field(default=None, max_length=60)
    weight: str = Field(default="", max_length=20)
    waist: str = Field(default="", max_length=20)
    sleep: str = Field(default="", max_length=20)
    soreness: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=500)


@app.on_event("startup")
def startup() -> None:
    init_db()


def _bearer_token_from_header(authorization: str | None, strict: bool) -> str | None:
    if not authorization:
        return None

    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        if strict:
            raise HTTPException(status_code=401, detail="Invalid authorization header.")
        return None

    return parts[1].strip()


def _require_user(authorization: str | None = Header(default=None)) -> dict:
    token = _bearer_token_from_header(authorization, strict=True)
    user = get_user_by_session(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    return user


def _optional_user(authorization: str | None = Header(default=None)) -> dict | None:
    token = _bearer_token_from_header(authorization, strict=False)
    if not token:
        return None
    return get_user_by_session(token)


def _build_auth_payload(user: dict) -> dict:
    token = create_session(user["id"])
    payload = build_app_state(user["id"], user.get("name", ""))
    payload["token"] = token
    return payload


@app.get("/", response_class=HTMLResponse)
def serve_frontend():
    html_path = Path(__file__).parent / "index.html"
    if not html_path.exists():
        return HTMLResponse("<h1>index.html not found</h1>", status_code=404)
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/personas")
def get_personas():
    excluded = {"system_prompt", "sources", "fallback_prefix", "fallback_response"}
    return [
        {key: value for key, value in persona.items() if key not in excluded}
        for persona in PERSONAS.values()
    ]


@app.get("/health")
def health():
    return {
        "status": "ok",
        "groq_configured": bool(GROQ_API_KEY),
        "personas": {pid: collection_doc_count(pid) for pid in PERSONAS},
    }


@app.post("/auth/signup")
def signup(request: SignupRequest):
    try:
        user = create_user(request.name, request.email, request.password)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _build_auth_payload(user)


@app.post("/auth/login")
def login(request: LoginRequest):
    user = authenticate_user(request.email, request.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return _build_auth_payload(user)


@app.post("/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    token = _bearer_token_from_header(authorization, strict=False)
    if token:
        delete_session(token)
    return {"status": "ok"}


@app.get("/app-state")
def app_state(current_user: dict = Depends(_require_user)):
    return build_app_state(current_user["id"], current_user.get("name", ""))


@app.put("/profile")
def update_profile(request: ProfileRequest, current_user: dict = Depends(_require_user)):
    profile = save_profile(current_user["id"], request.model_dump())
    return {"profile": profile}


@app.put("/selection")
def update_selection(
    request: TrainerSelectionRequest,
    current_user: dict = Depends(_require_user),
):
    if request.trainerId not in PERSONAS:
        raise HTTPException(status_code=404, detail="Trainer not found.")
    trainer_id = save_selected_trainer(current_user["id"], request.trainerId)
    return {"selectedTrainerId": trainer_id}


@app.post("/scans")
def create_scan(request: MealScanRequest, current_user: dict = Depends(_require_user)):
    scan = create_meal_scan(current_user["id"], request.model_dump())
    return {"scan": scan}


@app.post("/body-logs")
def add_body_log(request: BodyLogRequest, current_user: dict = Depends(_require_user)):
    body_log = create_body_log(current_user["id"], request.model_dump())
    return {"bodyLog": body_log}


@app.post("/chat/{persona_id}")
def chat_with_persona(
    persona_id: str,
    request: ChatRequest,
    current_user: dict | None = Depends(_optional_user),
):
    if persona_id not in PERSONAS:
        raise HTTPException(status_code=404, detail=f"Persona '{persona_id}' not found")

    history = request.history
    if current_user is not None:
        history = list_recent_chat_history(current_user["id"], persona_id, limit=12)

    try:
        result = chat(
            persona_id=persona_id,
            user_message=request.message,
            history=history,
        )

        response = {
            "reply": result["reply"],
            "persona_name": result["persona_name"],
            "backend_mode": result["backend_mode"],
            "sources": result["sources"],
        }

        if current_user is not None:
            user_message = create_chat_message(
                current_user["id"],
                persona_id,
                "user",
                request.message,
            )
            assistant_message = create_chat_message(
                current_user["id"],
                persona_id,
                "assistant",
                result["reply"],
            )
            response["user_message"] = user_message
            response["assistant_message"] = assistant_message

        return response
    except Exception as exc:
        logger.error("Chat error for '%s': %s", persona_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
