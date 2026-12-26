(() => {
  const exportDialog = document.querySelector("#community-export-dialog");
  const matchDialog = document.querySelector("#community-match-dialog");
  if (!exportDialog && !matchDialog) return;
  const status = document.querySelector("#community-export-status");
  const versions = JSON.parse(document.querySelector("#community-rating-versions-data").textContent || "[]");
  const players = JSON.parse(document.querySelector("#community-players-data").textContent || "[]");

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

  if (matchDialog) {
    wireBindings(matchDialog);
    window.DarkboardForms.wireFormDialog({
      dialog: matchDialog,
      openers: "#start-community-match",
      closeSelector: "[data-close-community-match]",
      endpoint: "/api/community/matches",
      buildPayload: (values) => ({
        public_rating_version: values.get("public_rating_version"),
        candidate_id: values.get("candidate_id"),
        reference_player_ids: referencePlayerIds(matchDialog),
      }),
      onSuccess: () => {
        window.location.href = "/matches";
      },
      fallbackError: "无法开始社区对局，请检查参考 AI 绑定与本地配置。",
    });
  }

  if (exportDialog) {
    wireBindings(exportDialog);
    window.DarkboardForms.wireFormDialog({
      dialog: exportDialog,
      openers: "#open-community-export",
      closeSelector: "[data-close-community-export]",
      endpoint: "/api/community/submissions",
      buildPayload: (values) => ({
        public_rating_version: values.get("public_rating_version"),
        candidate_id: values.get("candidate_id"),
        reference_player_ids: referencePlayerIds(exportDialog),
        display_name: values.get("display_name"),
        model_label: values.get("model_label"),
        github_username: values.get("github_username"),
      }),
      onOpen: () => {
        if (status) status.textContent = "";
      },
      onSuccess: (body) => {
        const blob = new Blob([JSON.stringify(body.submission, null, 2) + "\n"], {
          type: "application/json",
        });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = body.filename;
        document.body.append(anchor);
        anchor.click();
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        if (status) status.textContent = `已生成 ${body.path}`;
      },
      fallbackError: "导出失败，请检查本地社区对局覆盖与参考 AI 绑定。",
    });
  }
})();
