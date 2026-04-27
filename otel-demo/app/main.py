"""
OpenTelemetry Demo App — FastAPI
Manual instrumentation only — no FastAPIInstrumentor, no pkg_resources dependency.
"""

import logging
import os
import random
import time

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")
OTLP_INSECURE = OTLP_ENDPOINT.startswith("http://")

resource = Resource.create({
    "service.name": os.getenv("OTEL_SERVICE_NAME", "otel-demo"),
    "service.version": "1.0.0",
    "deployment.environment": os.getenv("DEPLOYMENT_ENV", "local"),
})

# ── Traces ───────────────────────────────────────────────────────────────────
tracer_provider = TracerProvider(resource=resource)
tracer_provider.add_span_processor(
    BatchSpanProcessor(OTLPSpanExporter(endpoint=OTLP_ENDPOINT, insecure=OTLP_INSECURE))
)
trace.set_tracer_provider(tracer_provider)
tracer = trace.get_tracer(__name__)

# ── Metrics ──────────────────────────────────────────────────────────────────
meter_provider = MeterProvider(
    resource=resource,
    metric_readers=[PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=OTLP_ENDPOINT, insecure=OTLP_INSECURE),
        export_interval_millis=10_000,
    )],
)
metrics.set_meter_provider(meter_provider)
meter = metrics.get_meter(__name__)

request_counter = meter.create_counter("app.requests.total",      description="Requests per endpoint")
error_counter   = meter.create_counter("app.errors.total",        description="Errors per endpoint")
latency_hist    = meter.create_histogram("app.request.duration_ms", unit="ms")

# ── Logs ─────────────────────────────────────────────────────────────────────
logger_provider = LoggerProvider(resource=resource)
logger_provider.add_log_record_processor(
    BatchLogRecordProcessor(OTLPLogExporter(endpoint=OTLP_ENDPOINT, insecure=OTLP_INSECURE))
)
set_logger_provider(logger_provider)
logging.getLogger().addHandler(LoggingHandler(level=logging.DEBUG, logger_provider=logger_provider))
logging.getLogger().setLevel(logging.INFO)
logger = logging.getLogger("otel-demo")

# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(title="OTEL Demo")

@app.middleware("http")
async def telemetry_middleware(request: Request, call_next):
    start = time.time()
    with tracer.start_as_current_span(f"{request.method} {request.url.path}") as span:
        span.set_attribute("http.method", request.method)
        span.set_attribute("http.url", str(request.url))
        response: Response = await call_next(request)
        duration_ms = (time.time() - start) * 1000
        span.set_attribute("http.status_code", response.status_code)
        request_counter.add(1, {"endpoint": request.url.path, "status": str(response.status_code)})
        latency_hist.record(duration_ms, {"endpoint": request.url.path})
        logger.info("request", extra={"path": request.url.path, "status": response.status_code, "ms": round(duration_ms, 1)})
        return response

@app.get("/")
async def root():
    return {"status": "ok", "message": "OpenTelemetry demo running"}

@app.get("/api")
async def api_endpoint():
    with tracer.start_as_current_span("api.process") as span:
        result = _internal_call()
        span.set_attribute("result.items", len(result["items"]))
    return {"status": "ok", "data": result}

def _internal_call() -> dict:
    with tracer.start_as_current_span("internal.service.call") as span:
        time.sleep(random.uniform(0.01, 0.05))
        items = [f"item-{i}" for i in range(random.randint(1, 5))]
        span.set_attribute("result.count", len(items))
        return {"items": items, "source": "internal"}

@app.get("/error")
async def error_endpoint():
    with tracer.start_as_current_span("error.handler") as span:
        try:
            raise ValueError("deliberate demo error")
        except ValueError as exc:
            span.record_exception(exc)
            span.set_status(trace.StatusCode.ERROR, str(exc))
            error_counter.add(1, {"endpoint": "/error"})
            logger.error("deliberate error", exc_info=True)
            return JSONResponse(status_code=500, content={"status": "error", "message": str(exc)})

@app.get("/slow")
async def slow_endpoint():
    with tracer.start_as_current_span("slow.operation") as span:
        delay = random.uniform(1.0, 3.0)
        span.set_attribute("delay_seconds", round(delay, 3))
        logger.info("sleeping", extra={"delay": delay})
        time.sleep(delay)
        return {"status": "ok", "slept_seconds": round(delay, 3)}