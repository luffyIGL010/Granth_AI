from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from chat import chat_reply, reset_chat

from database import (
    get_all_conversations,
    get_conversation,
    get_messages,
    delete_conversation,
    register_user,
    login_user
)

from rag import (
    retrieve_context,
    generate_answer,
    collection as pdf_collection
)

from video_rag import (
    retrieve_video_context,
    generate_video_answer,
    collection as video_collection,
    format_timestamp,
    create_timestamp_url
)


# ==========================================
# FASTAPI CONFIGURATION
# ==========================================

app = FastAPI(
    title="Granth AI",
    description="PDF and YouTube RAG Assistant",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"]
)


# ==========================================
# REQUEST MODELS
# ==========================================

class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class QuestionRequest(BaseModel):
    question: str


class ChatRequest(BaseModel):
    session_id: str
    message: str
    user_id: str = "user_001"


def validate_question(question):

    question = question.strip()

    if not question:
        raise HTTPException(
            status_code=400,
            detail="Please enter a question."
        )

    return question


# ==========================================
# AUTHENTICATION ROUTES
# ==========================================

@app.post("/register")
def register(request: RegisterRequest):

    if (
        not request.name.strip()
        or not request.email.strip()
        or len(request.password) < 4
    ):
        raise HTTPException(
            status_code=400,
            detail="Valid name, email, and password (min 4 characters) required."
        )

    user = register_user(
        request.name,
        request.email,
        request.password
    )

    if user is None:
        raise HTTPException(
            status_code=409,
            detail="Email is already registered."
        )

    return {
        "message": "Registration successful.",
        "user": user
    }


@app.post("/login")
def login(request: LoginRequest):

    user = login_user(
        request.email,
        request.password
    )

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password."
        )

    return {
        "message": "Login successful.",
        "user": user
    }


# ==========================================
# PDF RESULT
# ==========================================

def get_pdf_result(question):

    contexts = retrieve_context(question)

    answer = generate_answer(
        question,
        contexts
    )

    sources = []
    seen = set()

    for item in contexts:

        metadata = item["metadata"]

        key = (
            metadata["book_name"],
            metadata["page"]
        )

        if key in seen:
            continue

        seen.add(key)

        sources.append({
            "book_name": metadata["book_name"],
            "page": metadata["page"],
            "similarity": round(
                float(item["similarity"]), 3
            )
        })

    return {
        "answer": answer,
        "sources": sources
    }


# ==========================================
# YOUTUBE RESULT
# ==========================================

def get_video_result(question):

    contexts = retrieve_video_context(question)

    answer = generate_video_answer(
        question,
        contexts
    )

    sources = []
    seen = set()

    for item in contexts:

        metadata = item["metadata"]

        timestamp = format_timestamp(
            metadata["start"]
        )

        key = (
            metadata["video_id"],
            timestamp
        )

        if key in seen:
            continue

        seen.add(key)

        sources.append({
            "video_title": metadata["video_title"],
            "video_url": metadata["video_url"],
            "timestamp": timestamp,
            "start_seconds": metadata["start"],
            "watch_url": create_timestamp_url(
                metadata["video_url"],
                metadata["start"]
            ),
            "similarity": round(
                float(item["final_score"]), 3
            )
        })

    return {
        "answer": answer,
        "sources": sources
    }


# ==========================================
# HOME & HEALTH ROUTES
# ==========================================

@app.get("/")
def home():

    return {
        "message": "Granth AI API is running!",
        "pdf_chunks": pdf_collection.count(),
        "video_chunks": video_collection.count()
    }


@app.get("/health")
def health():

    return {
        "status": "healthy",
        "pdf_chunks": pdf_collection.count(),
        "video_chunks": video_collection.count()
    }


# ==========================================
# PDF API
# ==========================================

@app.post("/ask")
def ask_pdf(request: QuestionRequest):

    question = validate_question(
        request.question
    )

    return {
        "question": question,
        "source_type": "pdf",
        **get_pdf_result(question)
    }


# ==========================================
# VIDEO API
# ==========================================

@app.post("/ask-video")
def ask_video(request: QuestionRequest):

    question = validate_question(
        request.question
    )

    return {
        "question": question,
        "source_type": "youtube",
        **get_video_result(question)
    }


# ==========================================
# COMBINED API
# ==========================================

@app.post("/ask-all")
def ask_all(request: QuestionRequest):

    question = validate_question(
        request.question
    )

    pdf_result = get_pdf_result(question)

    video_result = get_video_result(question)

    return {
        "question": question,
        "pdf": pdf_result,
        "youtube": video_result
    }


# ==========================================
# CHAT API
# ==========================================

@app.post("/chat")
def chat(request: ChatRequest):

    message = request.message.strip()

    if not message:
        raise HTTPException(
            status_code=400,
            detail="Please enter a message."
        )

    try:
        reply, suggestions = chat_reply(
            request.session_id,
            message,
            user_id=request.user_id
        )
    except Exception as error:
        print(f"Chat error: {error}")
        raise HTTPException(
            status_code=500,
            detail="Chat model se jawab nahi aaya."
        )

    return {
        "session_id": request.session_id,
        "reply": reply,
        "suggestions": suggestions
    }


# ==========================================
# CHAT HISTORY API
# ==========================================

@app.get("/conversations")
def list_conversations():

    conversations = get_all_conversations(limit=50)

    return {
        "total": len(conversations),
        "conversations": conversations
    }


@app.get("/conversations/{session_id}")
def get_chat_history(session_id: str):

    conversation = get_conversation(session_id)

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found."
        )

    messages = get_messages(session_id)

    return {
        "conversation": conversation,
        "messages": messages
    }


@app.delete("/conversations/{session_id}")
def remove_conversation(session_id: str):

    deleted = delete_conversation(session_id)

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found."
        )

    # Clear in-memory session too
    reset_chat(session_id)

    return {
        "message": "Conversation deleted successfully.",
        "session_id": session_id
    }
