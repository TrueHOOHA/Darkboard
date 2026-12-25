const versionSelector = document.querySelector("#rating-version-selector");
if (versionSelector) {
  versionSelector.addEventListener("change", () => {
    window.location.href = `/?version=${encodeURIComponent(versionSelector.value)}`;
  });
}
const calibrationDialog = document.querySelector("#calibration-dialog");
if (calibrationDialog) {
  const form = calibrationDialog.querySelector("#calibration-form");
  const error = form.querySelector(".form-error");
  document.querySelector("#calibrate-pool").addEventListener("click", () => calibrationDialog.showModal());
  calibrationDialog.querySelectorAll("[data-close-calibration]").forEach((button) => button.addEventListener("click", () => calibrationDialog.close()));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const playerIds = values.getAll("player_ids");
    if (playerIds.length < 2) {
      error.textContent = "至少选择两名不同 AI。";
      error.hidden = false;
      return;
    }
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    error.hidden = true;
    try {
      const response = await fetch("/api/rating-versions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: values.get("name"), player_ids: playerIds }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "无法启动校准");
      calibrationDialog.close();
      window.location.href = `/?version=${body.version.id}`;
    } catch (exception) {
      error.textContent = exception.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });
}
const evaluationDialog = document.querySelector("#evaluation-dialog");
if (evaluationDialog) {
  const form = evaluationDialog.querySelector("#evaluation-form");
  const error = form.querySelector(".form-error");
  document.querySelector("#new-evaluation").addEventListener("click", () => evaluationDialog.showModal());
  evaluationDialog.querySelectorAll("[data-close-evaluation]").forEach((button) => button.addEventListener("click", () => evaluationDialog.close()));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    error.hidden = true;
    try {
      const response = await fetch("/api/evaluations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          rating_version_id: values.get("rating_version_id"),
          candidate_id: values.get("candidate_id"),
          pairs_per_reference: Number(values.get("pairs_per_reference")),
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "无法启动评测");
      evaluationDialog.close();
      window.location.reload();
    } catch (exception) {
      error.textContent = exception.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });
}
if (document.querySelector("[data-rating-running]")) {
  window.setTimeout(() => window.location.reload(), 750);
}
