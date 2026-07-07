import time
import uuid
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp

# ---------------------------------------------------------------------------
# Config — the two TODOs below need real values before this is graded.
# ---------------------------------------------------------------------------
ASSIGNED_ORIGIN = "https://app-882njc.example.com"
EXAM_PAGE_ORIGIN = "https://exam.sanand.workers.dev"

ALLOWED_ORIGINS = [ASSIGNED_ORIGIN, EXAM_PAGE_ORIGIN]

RATE_LIMIT_MAX = 14        # requests
RATE_LIMIT_WINDOW = 10.0   # seconds

RESPONDER_EMAIL = "23f3001835@ds.study.iitm.ac.in"

app = FastAPI()


# ---------------------------------------------------------------------------
# Middleware 1: Request-context propagator
# ---------------------------------------------------------------------------
class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming_id = request.headers.get("X-Request-ID")
        request_id = incoming_id if incoming_id else str(uuid.uuid4())
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


# ---------------------------------------------------------------------------
# Middleware 2: Per-client rate limiter (sliding window)
# ---------------------------------------------------------------------------
class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, max_requests: int, window_seconds: float):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        client_id = request.headers.get("X-Client-Id", "anonymous")
        now = time.monotonic()
        bucket = self._hits[client_id]

        # Drop timestamps that have fallen out of the trailing window.
        while bucket and now - bucket[0] > self.window_seconds:
            bucket.popleft()

        if len(bucket) >= self.max_requests:
            return JSONResponse(
                status_code=429,
                content={"detail": "rate limit exceeded", "client_id": client_id},
            )

        bucket.append(now)
        return await call_next(request)


# ---------------------------------------------------------------------------
# Assemble the stack.
#
# Starlette makes the *last* middleware added the *outermost* layer. So:
#   - RequestContextMiddleware is added first  -> innermost (right next to
#     the route, so request.state.request_id exists when the handler runs)
#   - RateLimitMiddleware      is added second -> middle
#   - CORSMiddleware           is added last   -> outermost, so it wraps
#     *every* response (including the 429s from the rate limiter) with the
#     correct Access-Control-Allow-Origin header, and it intercepts
#     preflight OPTIONS requests before they ever reach the inner layers.
# ---------------------------------------------------------------------------
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    max_requests=RATE_LIMIT_MAX,
    window_seconds=RATE_LIMIT_WINDOW,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["X-Request-ID", "X-Client-Id", "Content-Type"],
    expose_headers=["X-Request-ID"],
)


@app.get("/ping")
async def ping(request: Request):
    return {"email": RESPONDER_EMAIL, "request_id": request.state.request_id}
