(() => {
  const matchDialog = document.querySelector("#benchmark-match-dialog");
  if (!matchDialog) return;
  const versions = JSON.parse(
    document.querySelector("#benchmark-rating-versions-data").textContent || "[]",
  );
  const players = JSON.parse(
    document.querySelector("#benchmark-players-data").textContent || "[]",
  );

  const wireBindings = (dialog) => {
    const versionSelect = dialog.querySelector("[data-version-select]");
    const container = dialog.querySelector("[data-reference-bindings]");
    const renderBindings = () => {
      const version = versions.find((item) => item.id === versionSelect.value);
      container.replaceChildren();
      if (!version) return;
      version.reference_players.forEach((reference) => {
        const label = document.createElement("label");
        label.textContent = `参考模型 ${reference.display_name} 的本地 AI`;
        const select = document.createElement("select");
        select.name = `reference_${reference.id}`;
        select.dataset.referenceBinding = reference.id;
        select.required = true;
        players.forEach((player) => {
          const option = document.createElement("option");
          option.value = player.id;
          option.textContent = player.name;
          select.append(option);
        });
        label.append(select);
        container.append(label);
      });
    };
    versionSelect.addEventListener("change", renderBindings);
    renderBindings();
  };

  const referencePlayerIds = (dialog) => {
    const mapping = {};
    dialog.querySelectorAll("[data-reference-binding]").forEach((select) => {
      mapping[select.dataset.referenceBinding] = select.value;
    });
    return mapping;
  };

  wireBindings(matchDialog);
  window.DarkboardForms.wireFormDialog({
    dialog: matchDialog,
    openers: "#start-benchmark-match",
    closeSelector: "[data-close-benchmark-match]",
    endpoint: "/api/benchmark/matches",
    validate: (values) => {
      const pairs = Number(values.get("pairs_per_reference"));
      if (!Number.isInteger(pairs) || pairs < 1 || pairs > 100) {
        throw new Error("每名参考 AI 的 Paired Match 组数必须是 1 到 100 的整数。");
      }
    },
    buildPayload: (values) => ({
      public_rating_version: values.get("public_rating_version"),
      candidate_id: values.get("candidate_id"),
      reference_player_ids: referencePlayerIds(matchDialog),
      pairs_per_reference: Number(values.get("pairs_per_reference")),
    }),
    onSuccess: () => {
      window.location.href = "/matches";
    },
    fallbackError: "无法开始基准对局，请检查参考 AI 绑定与本地配置。",
  });
})();
