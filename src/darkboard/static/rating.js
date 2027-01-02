const updateQuery = (changes) => {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === "") url.searchParams.delete(key);
    else url.searchParams.set(key, value);
  }
  window.location.href = url.toString();
};

document.querySelectorAll(".version-selector").forEach((selector) => {
  selector.addEventListener("change", () => {
    const param = selector.dataset.param;
    const changes = { [param]: selector.value };
    if (param === "chess_version") changes.version = null;
    updateQuery(changes);
  });
});

const sortSelector = document.querySelector("#rating-sort");
if (sortSelector) {
  sortSelector.addEventListener("change", () => {
    updateQuery({ sort: sortSelector.value === "name" ? null : sortSelector.value });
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
      const pairs = Number(values.get("pairs_per_matchup"));
      if (!Number.isInteger(pairs) || pairs < 1 || pairs > 1000) {
        throw new Error("每个配对的 Paired Match 组数必须是 1 到 1000 的整数。");
      }
    },
    buildPayload: (values) => ({
      game_kind: values.get("game_kind"),
      name: values.get("name"),
      player_ids: values.getAll("player_ids"),
      pairs_per_matchup: Number(values.get("pairs_per_matchup")),
    }),
    onSuccess: (body) => {
      updateQuery({ [`${body.version.game_kind}_version`]: body.version.id });
    },
    fallbackError: "无法启动校准",
  });
}

const evaluationDialog = document.querySelector("#evaluation-dialog");
if (evaluationDialog) {
  const versions = JSON.parse(evaluationDialog.dataset.evaluationVersions || "[]");
  const versionSelect = evaluationDialog.querySelector("#evaluation-version-select");
  const candidateSelect = evaluationDialog.querySelector("#evaluation-candidate-select");
  const syncCandidates = () => {
    const selected = versions.find((version) => version.id === versionSelect.value);
    candidateSelect.replaceChildren();
    (selected ? selected.candidates : []).forEach((candidate) => {
      const option = document.createElement("option");
      option.value = candidate.id;
      option.textContent = candidate.name;
      candidateSelect.append(option);
    });
  };
  versionSelect.addEventListener("change", syncCandidates);

  window.DarkboardForms.wireFormDialog({
    dialog: evaluationDialog,
    openers: "#new-evaluation",
    closeSelector: "[data-close-evaluation]",
    endpoint: "/api/evaluations",
    onOpen: syncCandidates,
    validate: (values) => {
      if (!values.get("rating_version_id")) throw new Error("请选择评分版本。");
      if (!values.get("candidate_id")) throw new Error("该评分版本暂无可用候选 AI。");
      const pairs = Number(values.get("pairs_per_reference"));
      if (!Number.isInteger(pairs) || pairs < 1 || pairs > 1000) {
        throw new Error("每名参考 AI 的 Paired Match 组数必须是 1 到 1000 的整数。");
      }
    },
    buildPayload: (values) => ({
      rating_version_id: values.get("rating_version_id"),
      candidate_id: values.get("candidate_id"),
      pairs_per_reference: Number(values.get("pairs_per_reference")),
    }),
    fallbackError: "无法启动评测",
  });
}
window.DarkboardForms.reloadWhen("[data-rating-running]", 750);
