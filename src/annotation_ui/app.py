"""Flask app for PH-VP-Impeach26 local annotation."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, render_template, request

from .store import ROLE_FIELDS, VALID_LABELS, AnnotationStore

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CSV = ROOT / "data" / "annotation" / "reddit_for_annotation.csv"


def create_app(csv_path: Path | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).parent / "templates"),
        static_folder=str(Path(__file__).parent / "static"),
    )
    store = AnnotationStore(csv_path or DEFAULT_CSV)
    app.config["STORE"] = store

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/stats")
    def api_stats():
        return jsonify(store.stats())

    @app.get("/api/queue")
    def api_queue():
        role = request.args.get("role", "a")
        filter_name = request.args.get("filter", "unlabeled")
        if role not in ROLE_FIELDS:
            return jsonify({"error": "invalid role"}), 400
        ids = store.list_ids(role=role, filter_name=filter_name)
        return jsonify({"ids": ids, "total": len(ids)})

    @app.get("/api/record/<record_id>")
    def api_record(record_id: str):
        role = request.args.get("role", "a")
        filter_name = request.args.get("filter", "unlabeled")
        row = store.get(record_id)
        if not row:
            return jsonify({"error": "not found"}), 404
        pos = store.queue_position(record_id, role=role, filter_name=filter_name)
        return jsonify({"record": row, "position": pos})

    @app.get("/api/navigate")
    def api_navigate():
        role = request.args.get("role", "a")
        filter_name = request.args.get("filter", "unlabeled")
        current = request.args.get("current") or None
        direction = int(request.args.get("direction", "1"))
        if role not in ROLE_FIELDS:
            return jsonify({"error": "invalid role"}), 400
        nxt = store.next_id(
            current, role=role, filter_name=filter_name, direction=direction
        )
        if nxt is None:
            return jsonify({"id": None, "done": True})
        return jsonify({"id": nxt, "done": False})

    @app.post("/api/label")
    def api_label():
        data = request.get_json(silent=True) or {}
        record_id = data.get("id")
        role = data.get("role", "a")
        label = data.get("label")
        advance = bool(data.get("advance", True))
        filter_name = data.get("filter", "unlabeled")

        if not record_id:
            return jsonify({"error": "id required"}), 400
        if role not in ROLE_FIELDS:
            return jsonify({"error": "invalid role"}), 400
        if label is not None and label not in VALID_LABELS and label != "":
            return jsonify({"error": "invalid label"}), 400

        try:
            row = store.set_label(
                record_id,
                role=role,
                label=label if label else None,
            )
        except KeyError:
            return jsonify({"error": "not found"}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        nxt = None
        if advance:
            nxt = store.next_id(
                record_id, role=role, filter_name=filter_name, direction=1
            )
            # After labeling under "unlabeled", current leaves the queue;
            # next_id from current may miss — jump to first remaining.
            if nxt is None and filter_name == "unlabeled":
                remaining = store.list_ids(role=role, filter_name=filter_name)
                nxt = remaining[0] if remaining else None

        return jsonify(
            {
                "record": row,
                "stats": store.stats(),
                "next_id": nxt,
            }
        )

    return app
