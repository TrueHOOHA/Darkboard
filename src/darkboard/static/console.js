const playerDialog = document.querySelector("#player-dialog");
if (playerDialog) {
  const form = playerDialog.querySelector("#player-form");
  const provider = form.elements.namedItem("provider");
  const updateProviderFields = () => {
    playerDialog.querySelectorAll("[data-provider-field]").forEach((field) => {
      field.hidden = field.dataset.providerField !== provider.value;
    });
  };
  provider.addEventListener("change", updateProviderFields);
  updateProviderFields();

  window.DarkboardForms.wireFormDialog({
    dialog: playerDialog,
    openers: "#configure-player, [data-open-player-dialog]",
    closeSelector: "[data-close-dialog]",
    endpoint: "/api/players",
    buildPayload: (values) => {
      const temperature = values.get("temperature");
      return {
        name: values.get("name"),
        provider: values.get("provider"),
        model: values.get("model"),
        base_url: values.get("base_url"),
        api_key: values.get("api_key") || null,
        temperature: temperature === "" ? null : Number(temperature),
        max_tokens: Number(values.get("max_tokens")),
        script: values.get("script") || "",
      };
    },
    fallbackError: "保存失败",
  });
}

const apiKeyDialog = document.querySelector("#api-key-dialog");
if (apiKeyDialog) {
  const form = apiKeyDialog.querySelector("#api-key-form");
  const playerIdInput = form.querySelector('[name="player_id"]');
  const apiKeyInput = form.querySelector('[name="api_key"]');
  const playerName = apiKeyDialog.querySelector("[data-key-player-name]");
  const title = apiKeyDialog.querySelector("[data-key-dialog-title]");

  window.DarkboardForms.wireFormDialog({
    dialog: apiKeyDialog,
    openers: "[data-open-key-dialog]",
    closeSelector: "[data-close-key-dialog]",
    endpoint: (values) => `/api/players/${encodeURIComponent(values.get("player_id"))}/api-key`,
    method: "PUT",
    buildPayload: (values) => ({ api_key: String(values.get("api_key")) }),
    onOpen: (button) => {
      playerIdInput.value = button.dataset.playerId || "";
      playerName.textContent = button.dataset.playerName || "";
      title.textContent = button.textContent.trim() === "更新密钥" ? "更新 API 密钥" : "补交 API 密钥";
      apiKeyInput.value = "";
    },
    onClose: () => { apiKeyInput.value = ""; },
    fallbackError: "保存密钥失败",
  });
}
