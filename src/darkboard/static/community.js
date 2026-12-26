(() => {
  const dialog = document.querySelector("#community-export-dialog");
  if (!dialog) return;
  const form = dialog.querySelector("#community-export-form");
  const openButton = document.querySelector("#open-community-export");
  const error = form.querySelector(".form-error");
  const status = form.querySelector("#community-export-status");
  const versionSelect = form.elements.namedItem("public_rating_version");
  const bindingsContainer = form.querySelector("[data-reference-bindings]");
  const versions = JSON.parse(document.querySelector("#community-benchmark-data").textContent || "[]");
  const players = JSON.parse(document.querySelector("#community-players-data").textContent || "[]");

  const showError = (message) => {
    error.textContent = message;
    error.hidden = false;
  };

  const renderBindings = () => {
    const version = versions.find((item) => item.id === versionSelect.value);
    bindingsContainer.replaceChildren();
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
      bindingsContainer.append(label);
    });
  };

  versionSelect.addEventListener("change", renderBindings);
  renderBindings();

  if (openButton) {
    openButton.addEventListener("click", () => {
      error.hidden = true;
      status.textContent = "";
      dialog.showModal();
    });
  }
  dialog.querySelectorAll("[data-close-community-export]").forEach((button) => {
    button.addEventListener("click", () => dialog.close());
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    status.textContent = "";
    const values = new FormData(form);
    const referencePlayerIds = {};
    bindingsContainer.querySelectorAll("[data-reference-binding]").forEach((select) => {
      referencePlayerIds[select.dataset.referenceBinding] = select.value;
    });
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    try {
      const response = await fetch("/api/community/submissions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          public_rating_version: values.get("public_rating_version"),
          candidate_id: values.get("candidate_id"),
          reference_player_ids: referencePlayerIds,
          display_name: values.get("display_name"),
          model_label: values.get("model_label"),
          github_username: values.get("github_username"),
        }),
      });
      let body = {};
      try {
        body = await response.json();
      } catch {
        body = {};
      }
      if (!response.ok) {
        throw new Error(typeof body.detail === "string" ? body.detail : "导出失败");
      }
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
      status.textContent = `已生成 ${body.path}`;
    } catch (exception) {
      showError(exception.message || "导出失败");
    } finally {
      submit.disabled = false;
    }
  });
})();
