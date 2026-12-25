const detail = document.querySelector("#match-detail");
if (detail) {
  const matchId = detail.dataset.matchId;
  const boardElement = document.querySelector("#chessboard");
  const moveList = document.querySelector("#move-list");
  const dialogueView = document.querySelector("#dialogue-view");
  const positionInput = document.querySelector("#replay-position");
  const positionLabel = document.querySelector("#replay-label");
  const playButton = document.querySelector("#play-replay");
  const pieces = { K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙", k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
  const initialFen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  let events = [];
  let moves = [];
  let current = -1;
  let dialogue = "white";
  let flipped = false;
  let playing = false;
  let playTimer = null;

  const movesSoFar = () => moves.slice(0, current + 1);
  const renderBoard = () => {
    const fen = current >= 0 ? moves[current].fen : initialFen;
    const placements = fen.split(" ")[0].split("/");
    const squares = new Map();
    placements.forEach((row, rankIndex) => {
      let file = 0;
      for (const token of row) {
        if (/\d/.test(token)) file += Number(token);
        else {
          squares.set(`${String.fromCharCode(97 + file)}${8 - rankIndex}`, token);
          file += 1;
        }
      }
    });
    boardElement.replaceChildren();
    const ranks = flipped ? [1, 2, 3, 4, 5, 6, 7, 8] : [8, 7, 6, 5, 4, 3, 2, 1];
    const files = flipped ? [7, 6, 5, 4, 3, 2, 1, 0] : [0, 1, 2, 3, 4, 5, 6, 7];
    ranks.forEach((rank, rowIndex) => files.forEach((file, fileIndex) => {
      const name = `${String.fromCharCode(97 + file)}${rank}`;
      const piece = squares.get(name);
      const square = document.createElement("div");
      square.className = `board-square ${(rowIndex + fileIndex) % 2 ? "dark" : "light"}`;
      square.dataset.square = name;
      square.setAttribute("role", "gridcell");
      square.setAttribute("aria-label", `${name}${piece ? ` ${piece}` : ""}`);
      if (piece) {
        square.textContent = pieces[piece];
        square.classList.add(piece === piece.toUpperCase() ? "white-piece" : "black-piece");
      }
      boardElement.append(square);
    }));
  };
  const renderMoves = () => {
    moveList.replaceChildren();
    moves.forEach((event, index) => {
      const item = document.createElement("li");
      item.dataset.move = event.move_uci;
      item.classList.toggle("current-move", index === current);
      const number = document.createElement("span");
      number.textContent = `${Math.floor(index / 2) + 1}${index % 2 ? "…" : "."}`;
      const move = document.createElement("strong");
      move.textContent = event.san;
      move.title = event.move_uci;
      item.append(number, move);
      item.addEventListener("click", () => { current = index; render(); });
      moveList.append(item);
    });
  };
  const renderDialogue = () => {
    dialogueView.replaceChildren();
    const selected = events.filter((event) => dialogue === "events"
      ? event.kind !== "message" && event.kind !== "move"
      : event.kind === "message" && event.actor === dialogue);
    selected.forEach((event) => {
      const row = document.createElement("div");
      row.className = "dialogue-message";
      const role = document.createElement("span");
      role.textContent = dialogue === "events" ? event.kind : ({ system: "规则", user: "裁判", assistant: "AI" }[event.role] || event.role);
      const text = document.createElement("pre");
      text.textContent = event.content;
      row.append(role, text);
      dialogueView.append(row);
    });
    document.querySelectorAll("[data-dialogue]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.dialogue === dialogue));
    });
  };
  const render = () => {
    positionInput.max = String(moves.length);
    positionInput.value = String(current + 1);
    positionLabel.textContent = `${current + 1} / ${moves.length}`;
    document.querySelector("#previous-move").disabled = current < 0;
    document.querySelector("#next-move").disabled = current >= moves.length - 1;
    renderBoard();
    renderMoves();
    renderDialogue();
  };
  const setEvents = (incoming) => {
    const known = new Set(events.map((event) => event.sequence));
    incoming.forEach((event) => { if (!known.has(event.sequence)) events.push(event); });
    events.sort((a, b) => a.sequence - b.sequence);
    moves = events.filter((event) => event.kind === "move");
    current = moves.length - 1;
    render();
  };
  const snapshot = async () => {
    const response = await fetch(`/api/matches/${matchId}`);
    if (!response.ok) return null;
    const body = await response.json();
    setEvents(body.events);
    const status = { running: "进行中", completed: "已完成", invalid: "无效" }[body.match.status];
    document.querySelector("#match-status").textContent = status;
    return body.match;
  };
  const stop = () => {
    playing = false;
    playButton.textContent = "播放";
    if (playTimer) window.clearTimeout(playTimer);
    playTimer = null;
  };
  const tick = () => {
    if (!playing) return;
    if (current >= moves.length - 1) { stop(); return; }
    current += 1;
    render();
    const speed = Number(document.querySelector("#replay-speed").value);
    playTimer = window.setTimeout(tick, 700 / speed);
  };
  document.querySelector("#previous-move").addEventListener("click", () => { stop(); current = Math.max(-1, current - 1); render(); });
  document.querySelector("#next-move").addEventListener("click", () => { stop(); current = Math.min(moves.length - 1, current + 1); render(); });
  playButton.addEventListener("click", () => {
    if (playing) { stop(); return; }
    if (current >= moves.length - 1) current = -1;
    playing = true;
    playButton.textContent = "暂停";
    render();
    tick();
  });
  positionInput.addEventListener("input", () => { stop(); current = Number(positionInput.value) - 1; render(); });
  document.querySelector("#flip-board").addEventListener("click", () => { flipped = !flipped; renderBoard(); });
  document.querySelectorAll("[data-dialogue]").forEach((button) => button.addEventListener("click", () => { dialogue = button.dataset.dialogue; renderDialogue(); }));
  document.querySelector("#replay-speed").addEventListener("change", () => { if (playing) tick(); });
  const match = await snapshot();
  if (match && match.status === "running") {
    const stream = new EventSource(`/api/matches/${matchId}/stream`);
    stream.onmessage = (message) => {
      const event = JSON.parse(message.data);
      setEvents([event]);
      if (event.kind === "status") { stream.close(); snapshot(); }
    };
    stream.onerror = () => { stream.close(); };
  }
}
