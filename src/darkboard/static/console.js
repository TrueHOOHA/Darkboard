const playerDialog = document.querySelector("#player-dialog");
if (playerDialog) {
  const form = playerDialog.querySelector("#player-form");
  const provider = form.elements.namedItem("provider");
  const error = form.querySelector(".form-error");
  const openers = document.querySelectorAll("#configure-player, [data-open-player-dialog]");
  openers.forEach((button) => button.addEventListener("click", () => playerDialog.showModal()));
  playerDialog.querySelectorAll("[data-close-dialog]").forEach((button) => {
    button.addEventListener("click", () => playerDialog.close());
  });
  const updateProviderFields = () => {
    playerDialog.querySelectorAll("[data-provider-field]").forEach((field) => {
      field.hidden = field.dataset.providerField !== provider.value;
    });
  };
  provider.addEventListener("change", updateProviderFields);
  updateProviderFields();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    const values = new FormData(form);
    const temperature = values.get("temperature");
    const payload = {
      name: values.get("name"),
      provider: values.get("provider"),
      model: values.get("model"),
      base_url: values.get("base_url"),
      api_key: values.get("api_key") || null,
      temperature: temperature === "" ? null : Number(temperature),
      max_tokens: Number(values.get("max_tokens")),
      script: values.get("script") || "",
    };
    try {
      const response = await fetch("/api/players", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "保存失败");
      playerDialog.close();
      window.location.reload();
    } catch (exception) {
      error.textContent = exception.message;
      error.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });
}
const apiKeyDialog = document.querySelector("#api-key-dialog");
if (apiKeyDialog) {
  const form = apiKeyDialog.querySelector("#api-key-form");
  const error = form.querySelector(".form-error");
  const playerIdInput = form.querySelector('[name="player_id"]');
  const apiKeyInput = form.querySelector('[name="api_key"]');
  const playerName = apiKeyDialog.querySelector("[data-key-player-name]");
  const title = apiKeyDialog.querySelector("[data-key-dialog-title]");
  const closeDialog = () => {
    apiKeyInput.value = "";
    apiKeyDialog.close();
  };
  document.querySelectorAll("[data-open-key-dialog]").forEach((button) => {
    button.addEventListener("click", () => {
      playerIdInput.value = button.dataset.playerId || "";
      playerName.textContent = button.dataset.playerName || "";
      title.textContent = button.textContent.trim() === "更新密钥" ? "更新 API 密钥" : "补交 API 密钥";
      error.hidden = true;
      apiKeyInput.value = "";
      apiKeyDialog.showModal();
    });
  });
  apiKeyDialog.querySelectorAll("[data-close-key-dialog]").forEach((button) => {
    button.addEventListener("click", closeDialog);
  });
  apiKeyDialog.addEventListener("close", () => {
    apiKeyInput.value = "";
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    const playerId = String(playerIdInput.value);
    const secret = String(apiKeyInput.value);
    try {
      const response = await fetch(`/api/players/${encodeURIComponent(playerId)}/api-key`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: secret }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "保存密钥失败");
      apiKeyInput.value = "";
      apiKeyDialog.close();
      window.location.reload();
    } catch (exception) {
      error.textContent = exception.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });
}
