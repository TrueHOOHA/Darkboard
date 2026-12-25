const detail = document.querySelector("#match-detail");
if (detail) {
  const matchId = detail.dataset.matchId;
  const gameKind = detail.dataset.gameKind || "chess";
  const firstSideLabel = detail.dataset.firstSide || "白方";
  const secondSideLabel = detail.dataset.secondSide || "黑方";
  const boardElement = document.querySelector("#chessboard");
  const turnIndicator = document.querySelector("#turn-indicator");
  const moveList = document.querySelector("#move-list");
  const dialogueView = document.querySelector("#dialogue-view");
  const positionInput = document.querySelector("#replay-position");
  const positionLabel = document.querySelector("#replay-label");
  const playButton = document.querySelector("#play-replay");
  const rulerTop = document.querySelector('[data-ruler="top"]');
  const rulerBottom = document.querySelector('[data-ruler="bottom"]');
  const initialRulerNames = {
    top: rulerTop.querySelector("strong").textContent,
    bottom: rulerBottom.querySelector("strong").textContent,
  };
  const chessPieces = { K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙", k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
  const xiangqiPieces = { K: "帅", A: "仕", B: "相", N: "马", R: "车", C: "炮", P: "兵", k: "将", a: "士", b: "象", n: "马", r: "车", c: "炮", p: "卒" };
  const initialFen = gameKind === "xiangqi"
    ? "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
    : "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  let matchStatus = detail.dataset.matchStatus || "running";
  let events = [];
  let moves = [];
  let current = -1;
  let dialogue = "white";
  let flipped = false;
  let playing = false;
  let playTimer = null;

  const currentFen = () => current >= 0 ? moves[current].fen : initialFen;

  const updateRulers = () => {
    const topLabel = flipped ? firstSideLabel : secondSideLabel;
    const bottomLabel = flipped ? secondSideLabel : firstSideLabel;
    rulerTop.querySelector("span").textContent = topLabel;
    rulerTop.querySelector("strong").textContent = flipped ? initialRulerNames.bottom : initialRulerNames.top;
    rulerBottom.querySelector("span").textContent = bottomLabel;
    rulerBottom.querySelector("strong").textContent = flipped ? initialRulerNames.top : initialRulerNames.bottom;
  };

  const renderChessBoard = (fen) => {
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
    boardElement.classList.remove("xiangqi-board");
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
        square.textContent = chessPieces[piece];
        square.classList.add(piece === piece.toUpperCase() ? "white-piece" : "black-piece");
      }
      boardElement.append(square);
    }));
  };

  const createXiangqiLines = () => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "xiangqi-lines");
    svg.setAttribute("viewBox", "0 0 9 10");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    const line = (x1, y1, x2, y2) => {
      const element = document.createElementNS("http://www.w3.org/2000/svg", "line");
      element.setAttribute("x1", x1); element.setAttribute("y1", y1);
      element.setAttribute("x2", x2); element.setAttribute("y2", y2);
      element.setAttribute("stroke", "#5a3a21");
      element.setAttribute("stroke-width", "0.035");
      svg.append(element);
    };
    for (let row = 0; row < 10; row += 1) line(0.5, row + 0.5, 8.5, row + 0.5);
    for (let file = 0; file < 9; file += 1) {
      if (file === 0 || file === 8) {
        line(file + 0.5, 0.5, file + 0.5, 9.5);
      } else {
        line(file + 0.5, 0.5, file + 0.5, 4.5);
        line(file + 0.5, 5.5, file + 0.5, 9.5);
      }
    }
    line(3.5, 0.5, 5.5, 2.5);
    line(5.5, 0.5, 3.5, 2.5);
    line(3.5, 7.5, 5.5, 9.5);
    line(5.5, 7.5, 3.5, 9.5);
    return svg;
  };

  const renderXiangqiBoard = (fen) => {
    const placements = fen.split(" ")[0].split("/");
    const squares = new Map();
    placements.forEach((row, rowIndex) => {
      const rank = 9 - rowIndex;
      let file = 0;
      for (const token of row) {
        if (/\d/.test(token)) file += Number(token);
        else {
          squares.set(`${String.fromCharCode(97 + file)}${rank}`, token);
          file += 1;
        }
      }
    });
    boardElement.classList.add("xiangqi-board");
    boardElement.replaceChildren(createXiangqiLines());
    const river = document.createElement("span");
    river.className = "river-label";
    river.setAttribute("aria-hidden", "true");
    river.textContent = "楚河 · 汉界";
    boardElement.append(river);
    const ranks = flipped ? [0, 1, 2, 3, 4, 5, 6, 7, 8, 9] : [9, 8, 7, 6, 5, 4, 3, 2, 1, 0];
    const files = flipped ? [8, 7, 6, 5, 4, 3, 2, 1, 0] : [0, 1, 2, 3, 4, 5, 6, 7, 8];
    ranks.forEach((rank) => files.forEach((file) => {
      const name = `${String.fromCharCode(97 + file)}${rank}`;
      const piece = squares.get(name);
      const square = document.createElement("div");
      square.className = "board-square";
      square.dataset.square = name;
      square.setAttribute("role", "gridcell");
      square.setAttribute("aria-label", `${name}${piece ? ` ${xiangqiPieces[piece]}` : ""}`);
      if (piece) {
        square.textContent = xiangqiPieces[piece];
        square.classList.add(piece === piece.toUpperCase() ? "white-piece" : "black-piece");
      }
      boardElement.append(square);
    }));
  };

  const renderBoard = () => {
    const fen = currentFen();
    if (gameKind === "xiangqi") renderXiangqiBoard(fen);
    else renderChessBoard(fen);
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
      move.textContent = event.san || event.move_uci;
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

  const renderTurn = () => {
    const atLatestPosition = current >= moves.length - 1;
    if (matchStatus !== "running" && atLatestPosition) {
      turnIndicator.textContent = "对局已结束";
      turnIndicator.dataset.turn = "ended";
      return;
    }
    const side = currentFen().split(" ")[1] === "b" ? "black" : "white";
    turnIndicator.textContent = side === "black" ? `${secondSideLabel}行动` : `${firstSideLabel}行动`;
    turnIndicator.dataset.turn = side;
  };

  const render = () => {
    positionInput.max = String(moves.length);
    positionInput.value = String(current + 1);
    positionLabel.textContent = `${current + 1} / ${moves.length}`;
    document.querySelector("#previous-move").disabled = current < 0;
    document.querySelector("#next-move").disabled = current >= moves.length - 1;
    updateRulers();
    renderBoard();
    renderTurn();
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
    matchStatus = body.match.status;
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
  document.querySelector("#flip-board").addEventListener("click", () => { flipped = !flipped; renderBoard(); updateRulers(); });
  document.querySelectorAll("[data-dialogue]").forEach((button) => button.addEventListener("click", () => { dialogue = button.dataset.dialogue; renderDialogue(); }));
  document.querySelector("#replay-speed").addEventListener("change", () => { if (playing) tick(); });
  const match = await snapshot();
  if (match && match.status === "running") {
    const stream = new EventSource(`/api/matches/${matchId}/stream`);
    stream.onmessage = (message) => {
      const event = JSON.parse(message.data);
      if (event.kind === "status") {
        matchStatus = event.content.startsWith("invalid:") ? "invalid" : "completed";
      }
      setEvents([event]);
      if (event.kind === "status") { stream.close(); snapshot(); }
    };
    stream.onerror = () => { stream.close(); };
  }
}
