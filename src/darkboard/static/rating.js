const versionSelector = document.querySelector("#rating-version-selector");
if (versionSelector) {
  versionSelector.addEventListener("change", () => {
    window.location.href = `/?version=${encodeURIComponent(versionSelector.value)}`;
  });
}

const calibrationDialog = document.querySelector("#calibration-dialog");
if (calibrationDialog) {
  window.DarkboardForms.wireFormDialog({
    dialog: calibrationDialog,
    openers: "#calibrate-pool",
    closeSelector: "[data-close-calibration]",
    endpoint: "/api/rating-versions",
    validate: (values) => {
      if (values.getAll("player_ids").length < 2) {
        throw new Error("至少选择两名不同 AI。");
      }
    },
    buildPayload: (values) => ({
      name: values.get("name"),
      player_ids: values.getAll("player_ids"),
    }),
    onSuccess: (body) => { window.location.href = `/?version=${body.version.id}`; },
    fallbackError: "无法启动校准",
  });
}

const evaluationDialog = document.querySelector("#evaluation-dialog");
if (evaluationDialog) {
  window.DarkboardForms.wireFormDialog({
    dialog: evaluationDialog,
    openers: "#new-evaluation",
    closeSelector: "[data-close-evaluation]",
    endpoint: "/api/evaluations",
    buildPayload: (values) => ({
      rating_version_id: values.get("rating_version_id"),
      candidate_id: values.get("candidate_id"),
      pairs_per_reference: Number(values.get("pairs_per_reference")),
    }),
    fallbackError: "无法启动评测",
  });
}
window.DarkboardForms.reloadWhen("[data-rating-running]", 750);
