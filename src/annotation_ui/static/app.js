(() => {
  const state = {
    role: "a",
    filter: "unlabeled",
    currentId: null,
    record: null,
  };
  let opChain = Promise.resolve();
  let queueGen = 0;
  let busy = false;

  const els = {
    role: document.getElementById("role"),
    filter: document.getElementById("filter"),
    queuePos: document.getElementById("queue-pos"),
    postText: document.getElementById("post-text"),
    postCard: document.getElementById("post-card"),
    metaSub: document.getElementById("meta-subreddit"),
    metaType: document.getElementById("meta-type"),
    metaScore: document.getElementById("meta-score"),
    metaId: document.getElementById("meta-id"),
    suggest: document.getElementById("suggest"),
    suggestValue: document.getElementById("suggest-value"),
    status: document.getElementById("status"),
    guide: document.getElementById("guide-dialog"),
    topStats: document.getElementById("top-stats"),
    humanStrip: document.getElementById("human-strip"),
  };

  function roleField(role) {
    if (role === "b") return "annotator_b";
    if (role === "adjudicator") return "adjudicated_label";
    return "annotator_a";
  }

  async function api(path, options) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
  }

  function setStatus(msg) {
    els.status.textContent = msg || "";
  }

  function renderStats(stats) {
    if (!stats) return;
    els.topStats.querySelector('[data-stat="total"]').textContent =
      `n ${stats.total}`;
    els.topStats.querySelector('[data-stat="a"]').textContent =
      `A ${stats.annotator_a_done}/${stats.total}`;
    els.topStats.querySelector('[data-stat="b"]').textContent =
      `B ${stats.annotator_b_done}/${stats.total}`;
    els.topStats.querySelector('[data-stat="disagree"]').textContent =
      `Δ ${stats.disagreements}`;
  }

  function highlightActive(label) {
    document.querySelectorAll(".label-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.label === label);
    });
  }

  function renderRecord(record, position) {
    state.record = record;
    state.currentId = record.id;

    els.postCard.style.animation = "none";
    // restart enter animation
    void els.postCard.offsetWidth;
    els.postCard.style.animation = "";

    els.postText.textContent = record.text_clean || "(empty)";
    els.metaSub.textContent = `r/${record.subreddit || "—"}`;
    els.metaType.textContent = record.record_type || "—";
    els.metaScore.textContent = `score ${record.score ?? "—"}`;
    els.metaId.textContent = `id ${record.id}`;

    const sug = record.label_suggestion;
    if (sug) {
      els.suggest.hidden = false;
      const conf = record.suggestion_confidence
        ? ` · ${Number(record.suggestion_confidence).toFixed(2)}`
        : "";
      els.suggestValue.textContent = `${sug}${conf}`;
    } else {
      els.suggest.hidden = true;
    }

    els.humanStrip.querySelector('[data-human="a"]').textContent =
      `A: ${record.annotator_a || "—"}`;
    els.humanStrip.querySelector('[data-human="b"]').textContent =
      `B: ${record.annotator_b || "—"}`;
    els.humanStrip.querySelector('[data-human="adj"]').textContent =
      `Adj: ${record.adjudicated_label || "—"}`;

    highlightActive(record[roleField(state.role)] || "");

    if (position) {
      els.queuePos.textContent = `Queue ${position.index} / ${position.total}`;
    }
  }

  async function loadRecord(id, gen) {
    const data = await api(
      `/api/record/${encodeURIComponent(id)}?role=${state.role}&filter=${state.filter}`
    );
    if (gen !== queueGen) return;
    renderRecord(data.record, data.position);
  }

  async function loadFirst(gen) {
    const mine = gen == null ? ++queueGen : gen;
    const nav = await api(
      `/api/navigate?role=${state.role}&filter=${state.filter}&direction=1`
    );
    if (mine !== queueGen) return;
    if (!nav.id) {
      state.currentId = null;
      state.record = null;
      els.postText.textContent =
        "Queue empty for this role/filter. Switch queue or role to continue.";
      els.postText.classList.add("empty-state");
      els.queuePos.textContent = "Queue 0 / 0";
      highlightActive("");
      return;
    }
    els.postText.classList.remove("empty-state");
    await loadRecord(nav.id, mine);
  }

  function enqueue(fn) {
    opChain = opChain.then(async () => {
      if (busy) return;
      busy = true;
      try {
        await fn();
      } finally {
        busy = false;
      }
    }).catch((err) => setStatus(String(err.message || err)));
    return opChain;
  }

  async function refreshStats() {
    const stats = await api("/api/stats");
    renderStats(stats);
  }

  function applyLabel(label, { advance = true } = {}) {
    return enqueue(async () => {
      if (!state.currentId) return;
      const gen = queueGen;
      setStatus("Saving…");
      const data = await api("/api/label", {
        method: "POST",
        body: JSON.stringify({
          id: state.currentId,
          role: state.role,
          label,
          advance,
          filter: state.filter,
        }),
      });
      if (gen !== queueGen) return;
      renderStats(data.stats);
      setStatus(label ? `Saved ${label}` : "Cleared");
      if (advance) {
        if (data.next_id) {
          await loadRecord(data.next_id, gen);
        } else {
          await loadFirst(gen);
          setStatus(label ? `Saved ${label} · queue finished` : "Cleared · queue finished");
        }
      } else if (data.record) {
        renderRecord(data.record, null);
        const pos = await api(
          `/api/record/${encodeURIComponent(state.currentId)}?role=${state.role}&filter=${state.filter}`
        );
        if (gen === queueGen) renderRecord(pos.record, pos.position);
      }
    });
  }

  function navigate(direction) {
    return enqueue(async () => {
      if (!state.currentId && direction < 0) return;
      const gen = queueGen;
      const nav = await api(
        `/api/navigate?role=${state.role}&filter=${state.filter}&current=${encodeURIComponent(
          state.currentId || ""
        )}&direction=${direction}`
      );
      if (gen !== queueGen) return;
      if (!nav.id) {
        setStatus(direction > 0 ? "End of queue" : "Start of queue");
        return;
      }
      await loadRecord(nav.id, gen);
    });
  }

  document.querySelectorAll(".label-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyLabel(btn.dataset.label));
  });

  document.getElementById("btn-prev").addEventListener("click", () => navigate(-1));
  document.getElementById("btn-skip").addEventListener("click", () => navigate(1));
  document.getElementById("btn-clear").addEventListener("click", () =>
    applyLabel("", { advance: false })
  );
  document.getElementById("btn-guide").addEventListener("click", () =>
    els.guide.showModal()
  );

  els.role.addEventListener("change", () => {
    state.role = els.role.value;
    enqueue(async () => {
      ++queueGen;
      await loadFirst(queueGen);
    });
  });
  els.filter.addEventListener("change", () => {
    state.filter = els.filter.value;
    enqueue(async () => {
      ++queueGen;
      await loadFirst(queueGen);
    });
  });

  window.addEventListener("keydown", (ev) => {
    const tag = (ev.target && ev.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (els.guide.open && ev.key !== "?" && ev.key !== "Escape") return;

    if (ev.key === "1") applyLabel("positive");
    else if (ev.key === "2") applyLabel("neutral");
    else if (ev.key === "3") applyLabel("negative");
    else if (ev.key === "ArrowRight") navigate(1);
    else if (ev.key === "ArrowLeft") navigate(-1);
    else if (ev.key === "u" || ev.key === "U") applyLabel("", { advance: false });
    else if (ev.key === "?") els.guide.showModal();
  });

  enqueue(async () => {
    await refreshStats();
    await loadFirst(queueGen);
  });
})();
