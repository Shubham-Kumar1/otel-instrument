# OTEL Demo — Full Observability Stack

A minimal, production-patterned app fully instrumented with **OpenTelemetry**: traces, metrics, and logs flowing through a Collector to Jaeger, Prometheus, and Grafana.

```
┌─────────────┐   OTLP/gRPC    ┌──────────────────┐
│  FastAPI App│───────────────►│  OTEL Collector   │
│  (port 8000)│                │  (port 4317/4318)  │
└─────────────┘                └────────┬─────┬────┘
                                        │     │
                     ┌──────────────────┘     └──────────────────┐
                     ▼                                            ▼
             ┌──────────────┐                          ┌──────────────────┐
             │   Jaeger UI  │                          │   Prometheus     │
             │  (port 16686)│                          │   (port 9090)    │
             └──────────────┘                          └────────┬─────────┘
                                                                │ scrapes
                                                       ┌────────▼─────────┐
                                                       │     Grafana      │
                                                       │   (port 3000)    │
                                                       └──────────────────┘
```

---

## Quick-start (Docker Compose)

```bash
# 1. Clone / enter the project
cd otel-demo

# 2. Build and start everything
docker compose up --build

# 3. Generate some traffic
curl http://localhost:8000/
curl http://localhost:8000/api
curl http://localhost:8000/slow
curl http://localhost:8000/error

# Or run a quick load loop
for i in $(seq 1 20); do
  curl -s http://localhost:8000/ &
  curl -s http://localhost:8000/api &
  curl -s http://localhost:8000/slow &
  curl -s http://localhost:8000/error &
done
```

| Service    | URL                     | Credentials  |
|------------|-------------------------|--------------|
| App        | http://localhost:8000   | —            |
| Jaeger     | http://localhost:16686  | —            |
| Prometheus | http://localhost:9090   | —            |
| Grafana    | http://localhost:3000   | admin / admin |

---

## Endpoints

| Endpoint    | What it does                                    |
|-------------|-------------------------------------------------|
| `GET /`     | Simple health-check — single auto-span          |
| `GET /api`  | Calls internal function → parent + child spans  |
| `GET /error`| Always returns 500 — span marked `ERROR`        |
| `GET /slow` | Sleeps 1–3 s — test latency dashboards          |

---

## Environment Variables

All OTEL config is via env vars. The defaults in `docker-compose.yml` work out of the box.

| Variable                          | Default                          | Purpose                           |
|-----------------------------------|----------------------------------|-----------------------------------|
| `OTEL_SERVICE_NAME`               | `otel-demo`                      | Service name in all backends      |
| `OTEL_EXPORTER_OTLP_ENDPOINT`     | `http://otel-collector:4317`     | Collector gRPC address            |
| `DEPLOYMENT_ENV`                  | `docker`                         | Custom resource attribute         |
| `OTEL_PROPAGATORS`                | `tracecontext,baggage`           | W3C trace context propagation     |
| `OTEL_TRACES_SAMPLER`             | `parentbased_always_on`          | Sampling strategy                 |

To send traces directly to Grafana Cloud or Honeycomb, change `OTEL_EXPORTER_OTLP_ENDPOINT` and add an `OTEL_EXPORTER_OTLP_HEADERS` env var with your API key.

---

## Viewing Traces in Jaeger

1. Open http://localhost:16686
2. Select **Service = otel-demo** in the left panel
3. Click **Find Traces**
4. Hit `/api` — you'll see a parent span (`GET /api`) with two child spans:
   - `api.process`
   - `internal.service.call`
5. Hit `/error` — the span will be red with `status=ERROR` and a recorded exception

---

## Viewing Metrics in Grafana

1. Open http://localhost:3000 → login `admin / admin`
2. Go to **Dashboards → OTEL Demo → OTEL Demo — App Metrics**
3. The dashboard shows:
   - **Request Rate** (per endpoint + status code)
   - **Error Rate**
   - **Latency p50/p90/p99** (histograms)
   - **Total requests** and **total errors** (stat panels)

### Useful PromQL queries

```promql
# Request rate per endpoint
rate(otel_demo_app_requests_total_total[1m])

# p99 latency
histogram_quantile(0.99, rate(otel_demo_app_request_duration_ms_bucket[1m]))

# Error rate
rate(otel_demo_app_errors_total_total[1m])

# Collector queue depth (health check)
otelcol_exporter_queue_size
```

---

## Kubernetes Deployment

```bash
# 1. Build and push your image
docker build -t your-registry/otel-demo:latest ./app
docker push your-registry/otel-demo:latest

# 2. Update the image name in k8s/app.yaml
#    spec.template.spec.containers[0].image

# 3. Apply all manifests
kubectl apply -f k8s/

# 4. Check pods are running
kubectl get pods

# 5. Port-forward to access services locally
kubectl port-forward svc/otel-demo  8000:80   &
kubectl port-forward svc/jaeger     16686:16686 &
kubectl port-forward svc/prometheus 9090:9090 &
kubectl port-forward svc/grafana    3000:3000 &
```

To change the OTEL backend without rebuilding the image, edit `k8s/app.yaml`'s ConfigMap section and re-apply:

```bash
kubectl apply -f k8s/app.yaml
kubectl rollout restart deployment/otel-demo
```

---

## Project Layout

```
otel-demo/
├── app/
│   ├── main.py              # FastAPI app + OTEL instrumentation
│   ├── requirements.txt
│   └── Dockerfile
├── otel-collector/
│   └── config.yaml          # Collector pipelines config
├── prometheus/
│   └── prometheus.yml       # Scrape targets
├── grafana/
│   ├── dashboards/
│   │   └── otel-demo.json   # Pre-built dashboard
│   └── provisioning/        # Auto-configured on startup
│       ├── datasources/
│       └── dashboards/
├── k8s/
│   ├── app.yaml             # App Deployment + Service + ConfigMap
│   ├── otel-collector.yaml  # Collector Deployment + Service + ConfigMap
│   └── observability.yaml   # Jaeger + Prometheus + Grafana
└── docker-compose.yml
```

---

## Extending

- **Add a new span**: wrap any function with `with tracer.start_as_current_span("my.span"):`.
- **Add a metric**: create a counter/histogram with `meter.create_counter(...)` and call `.add()`.
- **Change sampler**: set `OTEL_TRACES_SAMPLER=traceidratio` + `OTEL_TRACES_SAMPLER_ARG=0.1` for 10% sampling.
- **Send to Grafana Cloud**: set `OTEL_EXPORTER_OTLP_ENDPOINT=https://otlp-gateway-prod-us-central-0.grafana.net/otlp` + `OTEL_EXPORTER_OTLP_HEADERS=Authorization=Basic <base64-token>`.
