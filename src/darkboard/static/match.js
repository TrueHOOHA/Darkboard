const detail = document.querySelector("#match-detail");
if (detail) {
  const matchId = detail.dataset.matchId;
  const gameKind = detail.dataset.gameKind;
  const firstSideLabel = detail.dataset.firstSide;
  const secondSideLabel = detail.dataset.secondSide;
  const initialFen = detail.dataset.initialFen;
  const initialSideToMove = detail.dataset.sideToMove || "white";
  const boardRows = Number(detail.dataset.boardRows) || 0;
  const boardColumns = Number(detail.dataset.boardColumns) || 0;
  const outcomeLabels = {
    white_win: detail.dataset.outcomeWhiteWin,
    black_win: detail.dataset.outcomeBlackWin,
    draw: detail.dataset.outcomeDraw,
  };
  const resultBadge = document.querySelector("#match-result");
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
  const goSize = boardColumns || 19;
  const goColumns = "abcdefghjklmnopqrst".slice(0, goSize);
  const goStarPoints = [3, 9, 15];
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

  const resetBoard = (className) => {
    boardElement.classList.remove("xiangqi-board", "go-board");
    if (className) boardElement.classList.add(className);
    boardElement.replaceChildren();
  };

  const parseFenSquares = (fen, bottomRank) => {
    const squares = new Map();
    fen.split(" ")[0].split("/").forEach((row, rowIndex) => {
      let file = 0;
      for (const token of row) {
        if (/\d/.test(token)) file += Number(token);
        else {
          squares.set(`${String.fromCharCode(97 + file)}${bottomRank - rowIndex}`, token);
          file += 1;
        }
      }
    });
    return squares;
  };

  const createBoardSvg = (className, viewBox) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", className);
    svg.setAttribute("viewBox", viewBox);
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    return svg;
  };

  const appendSvgLine = (svg, x1, y1, x2, y2) => {
    const element = document.createElementNS("http://www.w3.org/2000/svg", "line");
    element.setAttribute("x1", x1); element.setAttribute("y1", y1);
    element.setAttribute("x2", x2); element.setAttribute("y2", y2);
    svg.append(element);
  };

  const renderChessBoard = (fen) => {
    const rows = boardRows || 8;
    const columns = boardColumns || 8;
    const squares = parseFenSquares(fen, rows);
    const ranks = Array.from({ length: rows }, (_, index) => (flipped ? index + 1 : rows - index));
    const files = Array.from({ length: columns }, (_, index) => (flipped ? columns - 1 - index : index));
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

  const xiangqiRows = () => boardRows || 10;
  const xiangqiColumns = () => boardColumns || 9;

  const createXiangqiLines = () => {
    const rows = xiangqiRows();
    const columns = xiangqiColumns();
    const svg = createBoardSvg("xiangqi-lines", `0 0 ${columns} ${rows}`);
    for (let row = 0; row < rows; row += 1) {
      appendSvgLine(svg, 0.5, row + 0.5, columns - 0.5, row + 0.5);
    }
    for (let file = 0; file < columns; file += 1) {
      if (file === 0 || file === columns - 1) {
        appendSvgLine(svg, file + 0.5, 0.5, file + 0.5, rows - 0.5);
      } else {
        appendSvgLine(svg, file + 0.5, 0.5, file + 0.5, rows / 2 - 0.5);
        appendSvgLine(svg, file + 0.5, rows / 2 + 0.5, file + 0.5, rows - 0.5);
      }
    }
    appendSvgLine(svg, 3.5, 0.5, 5.5, 2.5);
    appendSvgLine(svg, 5.5, 0.5, 3.5, 2.5);
    appendSvgLine(svg, 3.5, rows - 2.5, 5.5, rows - 0.5);
    appendSvgLine(svg, 5.5, rows - 2.5, 3.5, rows - 0.5);
    return svg;
  };

  const renderXiangqiBoard = (fen) => {
    const rows = xiangqiRows();
    const columns = xiangqiColumns();
    const squares = parseFenSquares(fen, rows - 1);
    boardElement.append(createXiangqiLines());
    const river = document.createElement("span");
    river.className = "river-label";
    river.setAttribute("aria-hidden", "true");
    river.textContent = "楚河 · 汉界";
    boardElement.append(river);
    const ranks = Array.from({ length: rows }, (_, index) => (flipped ? index : rows - 1 - index));
    const files = Array.from({ length: columns }, (_, index) => (flipped ? columns - 1 - index : index));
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

  const parseGoSquares = (fen) => {
    const squares = new Map();
    fen.split(" ")[0].split("/").forEach((row, rowIndex) => {
      for (let file = 0; file < row.length; file += 1) {
        const token = row[file];
        if (token === ".") continue;
        squares.set(`${goColumns[file]}${goSize - rowIndex}`, token);
      }
    });
    return squares;
  };

  const createGoMarkings = () => {
    const svg = createBoardSvg("go-lines", `0 0 ${goSize} ${goSize}`);
    for (let index = 0; index < goSize; index += 1) {
      appendSvgLine(svg, 0.5, index + 0.5, goSize - 0.5, index + 0.5);
      appendSvgLine(svg, index + 0.5, 0.5, index + 0.5, goSize - 0.5);
    }
    goStarPoints.forEach((row) => goStarPoints.forEach((column) => {
      const star = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      star.setAttribute("class", "go-star");
      star.setAttribute("cx", column + 0.5);
      star.setAttribute("cy", row + 0.5);
      star.setAttribute("r", "0.18");
      svg.append(star);
    }));
    return svg;
  };

  const appendGoCoordinateLabels = (labels, className, axes, buildPosition) => {
    labels.forEach((label, index) => {
      axes.forEach((axis) => {
        const span = document.createElement("span");
        span.className = className;
        span.dataset.axis = axis;
        span.setAttribute("aria-hidden", "true");
        span.textContent = String(label);
        const { row, column } = buildPosition(axis, index);
        span.style.gridRow = String(row);
        span.style.gridColumn = String(column);
        boardElement.append(span);
      });
    });
  };

  const renderGoBoard = (fen) => {
    const squares = parseGoSquares(fen);
    boardElement.append(createGoMarkings());
    const lastGridLine = goSize + 2;
    const columnOrder = flipped ? [...goColumns].reverse() : [...goColumns];
    const rowOrder = flipped
      ? Array.from({ length: goSize }, (_, index) => index + 1)
      : Array.from({ length: goSize }, (_, index) => goSize - index);
    appendGoCoordinateLabels(
      columnOrder, "go-column-label", ["top", "bottom"],
      (axis, index) => ({ row: axis === "top" ? 1 : lastGridLine, column: index + 2 }),
    );
    appendGoCoordinateLabels(
      rowOrder, "go-row-label", ["left", "right"],
      (axis, index) => ({ row: index + 2, column: axis === "left" ? 1 : lastGridLine }),
    );
    for (let visualRow = 0; visualRow < goSize; visualRow += 1) {
      const rank = flipped ? visualRow + 1 : goSize - visualRow;
      for (let visualColumn = 0; visualColumn < goSize; visualColumn += 1) {
        const fileIndex = flipped ? goSize - 1 - visualColumn : visualColumn;
        const name = `${goColumns[fileIndex]}${rank}`;
        const token = squares.get(name);
        const point = document.createElement("div");
        point.className = "board-square go-point";
        point.dataset.square = name;
        point.setAttribute("role", "gridcell");
        point.style.gridRow = String(visualRow + 2);
        point.style.gridColumn = String(visualColumn + 2);
        if (token) {
          const color = token === "B" ? "black" : "white";
          point.dataset.stone = color;
          point.classList.add(color === "black" ? "go-black" : "go-white");
          point.setAttribute("aria-label", `${name} ${color === "black" ? "黑子" : "白子"}`);
        } else {
          point.setAttribute("aria-label", name);
        }
        boardElement.append(point);
      }
    }
  };

  const renderers = {
    chess: {
      boardClass: null,
      usesRulers: false,
      legacyFirstTurnToken: "w",
      draw: renderChessBoard,
    },
    xiangqi: {
      boardClass: "xiangqi-board",
      usesRulers: true,
      legacyFirstTurnToken: "w",
      draw: renderXiangqiBoard,
    },
    go: {
      boardClass: "go-board",
      usesRulers: true,
      legacyFirstTurnToken: "b",
      draw: renderGoBoard,
    },
  };
  const renderer = renderers[gameKind] || renderers.chess;

  const renderBoard = () => {
    resetBoard(renderer.boardClass);
    renderer.draw(currentFen());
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

  const legacySideToMove = () => {
    const turnToken = currentFen().split(" ")[1];
    return turnToken === renderer.legacyFirstTurnToken ? "white" : "black";
  };

  const sideToMoveAt = () => {
    if (current < 0) return initialSideToMove;
    const move = moves[current];
    if (move.side_to_move) return move.side_to_move;
    return legacySideToMove();
  };

  const renderTurn = () => {
    const atLatestPosition = current >= moves.length - 1;
    if (matchStatus !== "running" && atLatestPosition) {
      turnIndicator.textContent = "对局已结束";
      turnIndicator.dataset.turn = "ended";
      return;
    }
    const side = sideToMoveAt();
    const firstToMove = side === "white";
    turnIndicator.textContent = firstToMove ? `${firstSideLabel}行动` : `${secondSideLabel}行动`;
    turnIndicator.dataset.turn = side;
  };

  const render = () => {
    positionInput.max = String(moves.length);
    positionInput.value = String(current + 1);
    positionLabel.textContent = `${current + 1} / ${moves.length}`;
    document.querySelector("#previous-move").disabled = current < 0;
    document.querySelector("#next-move").disabled = current >= moves.length - 1;
    if (renderer.usesRulers) updateRulers();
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
    if (resultBadge) {
      const outcome = body.match.outcome;
      resultBadge.textContent = outcome ? (outcomeLabels[outcome] || "—") : "—";
    }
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
  document.querySelector("#flip-board").addEventListener("click", () => {
    flipped = !flipped;
    renderBoard();
    if (renderer.usesRulers) updateRulers();
  });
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
