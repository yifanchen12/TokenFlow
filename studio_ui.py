"""Offline, self-contained TokenFlow conversation workspace."""

PAGE = r'''<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
    <title>TokenFlow</title>
    <style>
      :root {
        color-scheme: light dark;
        --bg: light-dark(#fcfbf8, #20221f);
        --rail: light-dark(#f1f0eb, #191b19);
        --fg: light-dark(#222520, #f4f2eb);
        --muted: light-dark(#62655e, #b3b8ae);
        --line: light-dark(#dcdcd4, #454941);
        --hover: light-dark(#e9e9e2, #30342f);
        --active: light-dark(#dfe8e0, #293e36);
        --blue: light-dark(#164b42, #9ed7c4);
        --red: light-dark(#ad2920, #ff9892);
      }
      * {
        box-sizing: border-box;
      }
      body {
        margin: 0;
        background: var(--bg);
        color: var(--fg);
        font:
          14px/1.55 "Segoe UI",
          "Microsoft YaHei",
          system-ui,
          sans-serif;
        display: flex;
        height: 100dvh;
        overflow: hidden;
      }
      button,
      input,
      textarea,
      select,
      a {
        font: inherit;
        color: inherit;
      }
      button,
      a {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        border: 0;
        background: transparent;
        border-radius: 8px;
        padding: 7px 9px;
        text-decoration: none;
        cursor: pointer;
        text-align: left;
      }
      button:hover,
      a:hover,
      select:hover {
        background: var(--hover);
      }
      button:disabled {
        opacity: 0.4;
        cursor: default;
      }
      button:focus-visible,
      a:focus-visible,
      select:focus-visible,
      input:focus-visible {
        outline: 2px solid var(--blue);
      }
      svg {
        width: 18px;
        height: 18px;
        flex: none;
        fill: none;
        stroke: currentColor;
        stroke-width: 1.7;
        stroke-linecap: round;
        stroke-linejoin: round;
      }
      [hidden] {
        display: none !important;
      }
      .row,
      header,
      footer {
        display: flex;
        align-items: center;
        gap: 5px;
        min-width: 0;
      }
      .grow {
        flex: 1;
        min-width: 0;
      }
      .clip {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        min-width: 0;
      }
      small,
      .muted {
        font-size: 12px;
        color: var(--muted);
      }
      aside {
        display: flex;
        flex-direction: column;
        width: 264px;
        flex: none;
        background: var(--rail);
        border-right: 1px solid var(--line);
        padding: 0 10px 12px;
      }
      header {
        height: 54px;
        flex: none;
        padding: 0 6px;
      }
      .brand {
        font-size: 16px;
        font-weight: 620;
        letter-spacing: -0.4px;
        gap: 10px;
      }
      .mark {
        width: 27px;
        height: 27px;
        border-radius: 9px;
        display: grid;
        place-items: center;
        color: var(--bg);
        background: var(--fg);
      }
      nav {
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: 1px;
      }
      nav button,
      aside a {
        min-width: 0;
        width: 100%;
        gap: 11px;
      }
      #tree {
        overflow: auto;
        margin: 16px -3px auto;
        padding: 0 3px 20px;
      }
      .section {
        font-size: 12px;
        font-weight: 550;
        color: var(--muted);
        padding: 4px 9px;
        margin-top: 6px;
      }
      .section button {
        padding: 4px;
      }
      .active {
        background: var(--active);
      }
      .thread {
        padding-left: 34px;
        font-size: 13px;
      }
      aside footer {
        padding-top: 8px;
        border-top: 1px solid var(--line);
      }
      main {
        display: flex;
        flex: 1;
        flex-direction: column;
        min-width: 0;
        position: relative;
      }
      main header {
        padding: 0 16px;
      }
      #scroll {
        flex: 1;
        overflow: auto;
        scrollbar-gutter: stable both-edges;
      }
      .column {
        max-width: 800px;
        width: calc(100% - 40px);
        margin: auto;
      }
      #feed {
        padding: 22px 0 18px;
      }
      #dock {
        padding-bottom: max(15px, env(safe-area-inset-bottom));
      }
      .empty #scroll {
        display: none;
      }
      .empty #dock {
        margin: auto auto;
        padding-bottom: 10vh;
        max-height: calc(100dvh - 54px);
        overflow: auto;
      }
      #intro,
      .shortcuts {
        display: none;
      }
      .empty #intro,
      .empty .shortcuts {
        display: flex;
        justify-content: center;
      }
      #intro {
        align-items: center;
        flex-direction: column;
        margin-bottom: 26px;
        text-align: center;
      }
      h1 {
        font-weight: 540;
        letter-spacing: -1.2px;
        font-size: clamp(26px, 3vw, 34px);
        line-height: 1.3;
        margin: 0 0 6px;
      }
      #here {
        font-size: 20px;
        color: var(--muted);
        max-width: 95%;
      }
      .shortcut,
      .shortcuts {
        gap: 8px;
        flex-wrap: wrap;
      }
      .shortcuts {
        margin-top: 20px;
        color: var(--muted);
        font-size: 13px;
      }
      .shortcuts button {
        border: 1px solid var(--line);
        border-radius: 24px;
        padding: 7px 14px;
      }
      #box {
        border: 1px solid var(--line);
        border-radius: 23px;
        background: var(--bg);
        box-shadow:
          0 3px 16px #0000000b,
          0 1px 3px #00000008;
        padding: 10px;
      }
      #box:focus-within {
        border-color: color-mix(in srgb, var(--muted) 55%, var(--line));
      }
      #box.drag {
        outline: 2px dashed var(--blue);
      }
      textarea {
        display: block;
        background: none;
        border: none;
        resize: none;
        width: 100%;
        font-size: 16px;
        line-height: 1.6;
        padding: 5px 9px;
        outline: 0;
        min-height: 65px;
        max-height: 30vh;
      }
      #tools {
        gap: 2px;
        flex-wrap: wrap;
      }
      #tools button {
        font-size: 13px;
        border-radius: 18px;
        min-height: 34px;
      }
      #tools .model {
        max-width: 45%;
      }
      button.solid,
      #send {
        color: var(--bg);
        background: var(--fg);
        justify-content: center;
      }
      #send {
        width: 34px;
        padding: 0;
      }
      #send svg {
        width: 20px;
        height: 20px;
        stroke-width: 2.2;
      }
      #under {
        padding: 7px 6px 0;
        color: var(--muted);
        font-size: 12px;
        flex-wrap: wrap;
      }
      #under button {
        padding: 3px 5px;
      }
      #chips {
        flex-wrap: wrap;
        max-height: 18vh;
        overflow: auto;
      }
      .chip {
        max-width: 230px;
        font-size: 12px;
        background: var(--rail);
        border: 1px solid var(--line);
      }
      .message {
        margin: 0 0 28px;
        font-size: 15px;
        line-height: 1.8;
        overflow-wrap: anywhere;
      }
      .user {
        width: fit-content;
        max-width: 86%;
        margin-left: auto;
        background: var(--hover);
        border-radius: 20px;
        padding: 10px 17px;
        white-space: pre-wrap;
      }
      .prose {
        white-space: pre-wrap;
      }
      .table-wrap {
        overflow: auto;
        margin: 12px 0;
      }
      table {
        border-collapse: collapse;
        width: 100%;
      }
      td,
      th {
        text-align: left;
        padding: 8px;
        border-bottom: 1px solid var(--line);
        min-width: 90px;
      }
      th {
        background: var(--rail);
      }
      .prose h3 {
        margin: 0.8em 0 0.2em;
      }
      .prose code {
        background: var(--rail);
        padding: 2px 4px;
        border-radius: 4px;
      }
      pre {
        overflow: auto;
        background: var(--rail);
        border-radius: 10px;
        padding: 14px;
        font-size: 13px;
        line-height: 1.6;
      }
      .actions {
        margin-top: 10px;
        color: var(--muted);
        font-size: 12px;
        flex-wrap: wrap;
      }
      .actions button {
        padding: 4px 7px;
      }
      details {
        margin-top: 10px;
        font-size: 13px;
        color: var(--muted);
        white-space: pre-wrap;
      }
      summary {
        cursor: pointer;
      }
      dialog {
        width: min(580px, 94vw);
        max-height: 85dvh;
        padding: 20px;
        border: 1px solid var(--line);
        border-radius: 18px;
        background: var(--bg);
        color: var(--fg);
        box-shadow: 0 18px 80px #0002;
        overflow-wrap: anywhere;
      }
      dialog::backdrop {
        background: #0005;
      }
      dialog h2 {
        font-size: 18px;
        margin: 0;
      }
      dialog header {
        height: auto;
        padding: 0;
        margin-bottom: 15px;
        position: sticky;
        top: -20px;
        background: var(--bg);
        z-index: 1;
        padding-block: 6px;
      }
      dialog input:not([type="checkbox"]),
      dialog select {
        width: 100%;
        padding: 9px;
        border: 1px solid var(--line);
        background: var(--bg);
        border-radius: 9px;
        margin: 4px 0 12px;
      }
      dialog label:not([hidden]) {
        display: block;
        margin: 8px 0;
      }
      .item {
        padding: 11px 0;
        border-bottom: 1px solid var(--line);
      }
      .item:last-child {
        border-bottom: none;
      }
      .stack {
        display: flex;
        flex-direction: column;
        align-items: stretch;
        gap: 4px;
      }
      .wrap {
        white-space: pre-wrap;
        overflow-wrap: anywhere;
        max-height: 45vh;
        overflow: auto;
      }
      .error {
        color: var(--red);
      }
      #notice {
        position: fixed;
        top: 60px;
        pointer-events: none;
        left: 50%;
        transform: translateX(-50%);
        background: var(--fg);
        color: var(--bg);
        border-radius: 12px;
        padding: 12px 18px;
        z-index: 9;
        max-width: 90vw;
        overflow-wrap: anywhere;
      }
      #banner {
        padding: 6px 14px;
        overflow-wrap: anywhere;
        max-height: 16vh;
        overflow: auto;
      }
      #shade {
        display: none;
      }
      body.collapsed aside,
      body:not(.collapsed) #toggle {
        display: none;
      }
      .tree-row {
        border-radius: 9px;
        gap: 0;
      }
      .tree-row:hover,
      .tree-row:focus-within {
        background: var(--hover);
      }
      .tree-row .manage {
        width: 32px;
        padding: 6px;
        color: var(--muted);
      }
      .tree-row .manage span {
        display: none;
      }
      .tree-row .thread {
        padding-left: 32px;
      }
      .tree-row.project > .grow {
        font-weight: 550;
      }
      .tree-row.active .grow {
        font-weight: 550;
      }
      .question {
        margin-bottom: 26px;
      }
      .question .user {
        margin-bottom: 0;
      }
      .question .actions {
        justify-content: flex-end;
        margin-top: 4px;
      }
      .citation {
        padding: 8px 12px;
        border-left: 2px solid var(--line);
        margin: 6px 0;
      }
      .citation p {
        color: var(--fg);
        margin: 6px 0 0;
      }
      .subhead {
        margin: 22px 0 6px;
        font-size: 15px;
      }
      .backup-actions,
      .confirm-actions {
        flex-wrap: wrap;
      }
      .backup-actions button {
        background: var(--rail);
      }
      .backup-actions button:hover {
        background: var(--hover);
      }
      #route {
        overflow-wrap: anywhere;
      }
      #route.cloud {
        color: var(--blue);
      }
      #scope {
        max-width: 48%;
      }
      #under {
        align-items: center;
        column-gap: 12px;
      }
      #dock {
        flex: none;
      }
      main:not(.empty) #dock {
        max-height: 65dvh;
        overflow: auto;
      }
      #editHint {
        padding: 5px 10px;
        font-size: 12px;
        color: var(--muted);
      }
      #projectTrail {
        color: var(--muted);
        max-width: 32%;
      }
      #projectTrail:not([hidden])::after {
        content: " /";
        margin-left: 6px;
      }
      #under .clip {
        min-width: 0;
      }
      #jump {
        position: absolute;
        right: 18px;
        top: 68px;
        z-index: 1;
        border: 1px solid var(--line);
        background: var(--bg);
        box-shadow: 0 2px 9px #0001;
        border-radius: 18px;
        font-size: 12px;
      }
      #jump svg {
        transform: rotate(180deg);
      }
      @media (hover: hover) and (min-width: 761px) {
        .tree-row:not(:hover):not(:focus-within):not(.active) .manage {
          opacity: 0;
        }
      }
      @media (max-width: 760px) {
        #tools {
          flex-wrap: nowrap;
        }
        #tools .grow {
          flex: 1 1 0;
        }
        #tools #model {
          min-width: 0;
          flex-shrink: 1;
        }
        #tools #model svg,
        #tools #effort svg {
          width: 13px;
        }
        #tools #send {
          flex: none;
        }
        #under {
          display: grid;
          grid-template-columns: minmax(0, 1fr) auto auto;
          row-gap: 0;
        }
        #scope {
          max-width: 100%;
        }
        #route {
          grid-row: 2;
          grid-column: 1 / -1;
          padding: 0 5px;
        }
        #workflow {
          grid-row: 1;
          grid-column: 2;
        }
        #preview {
          grid-row: 1;
          grid-column: 3;
        }
        #projectTrail {
          display: none;
        }
        .tree-row .manage,
        .section button {
          min-height: 38px;
          min-width: 38px;
          justify-content: center;
        }
        .actions button {
          min-height: 34px;
        }
        .shortcuts {
          gap: 5px;
        }
        .message {
          font-size: 15px;
        }
        .question .user {
          max-width: 94%;
        }
        dialog {
          padding: 16px;
        }
        dialog header {
          top: -16px;
        }
        dialog input,
        dialog select {
          font-size: 16px;
        }
        #tree {
          min-height: 100px;
        }
        aside {
          overflow: auto;
          position: fixed;
          inset: 0 auto 0 0;
          z-index: 4;
          width: min(300px, 85vw);
        }
        body:not(.collapsed) #shade {
          display: block;
          position: fixed;
          inset: 0;
          z-index: 3;
          background: #0005;
        }
        .column {
          width: calc(100% - 24px);
        }
        main header {
          padding: 0 9px;
        }
        #tools button {
          padding: 6px;
        }
        #tools .model {
          max-width: 38%;
        }
        .wide {
          display: none;
        }
        .empty #dock {
          padding-bottom: 3vh;
        }
        .shortcuts button {
          padding: 6px 10px;
        }
        #scroll {
          scrollbar-gutter: auto;
        }
      }
      @media (max-width: 380px) {
        #tools #strategyName,
        #tools #effort svg {
          display: none;
        }
        #tools #model {
          max-width: 42%;
        }
        .shortcuts button {
          font-size: 12px;
          padding: 6px 8px;
        }
      }
      @media (max-height: 540px) {
        .empty #dock {
          padding-bottom: 10px;
        }
        .empty #intro {
          margin: 6px auto;
        }
        .empty #intro h1,
        .empty .shortcuts {
          display: none;
        }
        #prompt {
          min-height: 44px;
          max-height: 18dvh;
        }
      }
          /* The paper palette keeps reading surfaces neutral and reserves green for actions. */
      .mark,.emblem {background:none;display:grid;place-items:center;color:var(--fg)}
      .mark{width:34px;height:34px}
      .mark svg,.emblem svg{width:100%;height:100%;stroke:none}
      .mark svg g,.emblem svg g{fill:currentColor}
      .emblem{width:68px;height:68px;margin-bottom:7px}
      .brand{gap:6px;font-size:19px;letter-spacing:-.65px}
      aside nav>button,aside nav>a{min-height:39px}
      .tree-row.active .grow{color:var(--blue)}
      #intro h1{font:500 clamp(29px,3.1vw,44px)/1.35 "Songti SC","STSong","SimSun",serif;letter-spacing:.015em;margin-bottom:10px}
      #here{font-size:15px;border-radius:22px;padding:6px 13px;color:var(--blue);background:var(--active)}
      #box{background:light-dark(#fff,#282b27);border-radius:20px;padding:13px;box-shadow:0 12px 34px #27291d0b,0 2px 5px #27291d08}
      #box:focus-within{border-color:light-dark(#799287,#8cb9a8);box-shadow:0 12px 38px #163b3010,0 0 0 2px #4779630c}
      #prompt::placeholder{color:var(--muted)}
      #send,button.solid{background:var(--blue);color:var(--bg)}
      #send:disabled{opacity:.55}
      #model{background:var(--rail)}
      .shortcuts button{border-color:transparent;border-radius:9px;color:var(--muted)}
      .shortcuts button:hover{color:var(--blue)}
      .user{background:var(--rail);line-height:1.75}
      .prose{line-height:1.85}
      .prose h3{font-size:1.17em;letter-spacing:.01em}
      .citation{border-left:2px solid var(--blue);padding-left:12px}
      dialog{border:1px solid var(--line);box-shadow:0 24px 100px #16181025}
      dialog::backdrop{background:#10191244;backdrop-filter:blur(4px)}
      dialog:has(.routing){width:min(660px,94vw)}
      .routing{font-variant-numeric:tabular-nums}
      .routing .muted,.routing small,.routeChoices small{display:block;line-height:1.6;margin:3px 0}
      .routing h3{font-size:14px;margin:0}
      .routing label:not([hidden]){margin:0;min-width:0}
      .routing select,.routing input:not([type="checkbox"]){margin:4px 0 0;padding:7px 9px;min-width:0}
      .routing input[type="checkbox"],.routeChoices input{accent-color:var(--blue);margin:3px 6px 0 0;vertical-align:text-top}
      .routing .pair{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px}
      .routing .flags{padding:12px 0 16px;display:grid;gap:9px}
      .routing .flags small,.routeChoices label small{padding-left:21px}
      .routing .sectionHead{display:flex;gap:8px;align-items:center;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:10px}
      .routing .sectionHead button,.routing .reset{font-size:12px;color:var(--blue);padding:5px}
      .routing details{white-space:normal;border:1px solid var(--line);border-radius:12px;color:var(--fg);padding:10px 12px}
      .routing summary{font-weight:600}
      .routing summary small{display:inline;font-weight:400;margin-left:8px}
      .routing .pair,.routing .rate{margin-top:10px}
      .routing .rate{display:grid;grid-template-columns:minmax(0,1.7fr) repeat(2,minmax(0,1fr));align-items:center;gap:8px;border-top:1px solid var(--line);padding-top:10px}
      .routing .rate label{font-size:12px;color:var(--muted)}
      .routing .rate input{font-size:14px;color:var(--fg)}
      .routing .bar{position:sticky;bottom:-20px;padding:12px 0;display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:var(--bg);border-top:1px solid var(--line);margin-top:12px}
      .routing .bar small{flex:1 1 120px;color:var(--blue)}
      .routing .bar small.error{color:var(--red)}
      .meter{height:6px;background:var(--rail);border-radius:5px;overflow:hidden;margin:8px 0}
      .meter>div{height:100%;background:var(--blue)}
      .totals{display:flex;flex-wrap:wrap;gap:12px 24px;padding:14px 16px;border-radius:12px;background:var(--rail)}
      .totals strong{display:block;font-size:23px;line-height:1.3;font-variant-numeric:tabular-nums}
      .totals small,.dataNote{color:var(--muted);font-size:13px}
      .memoryText{width:100%;resize:vertical;border:1px solid var(--line);border-radius:10px;padding:10px}
      .vote[aria-pressed=true]{background:var(--active);color:var(--blue)}
      #desktopPrefs{flex:none}
      .routeChoices label:not([hidden]){padding:8px 2px;margin:0;border-bottom:1px solid var(--line)}
      .routeChoices label:last-child{border-bottom:0}
      .runPlan{background:var(--rail);border-radius:13px;padding:14px 16px;margin:12px 0;overflow-wrap:anywhere}
      .runPlan strong{font-size:16px;color:var(--blue)}
      .runPlan p{margin:5px 0 9px}
      .runPlan details{padding:6px 0}
      .runPlan .wrap{max-height:220px;overflow:auto}
      .runPlan button{background:var(--active);color:var(--blue);margin:4px 6px 0 0;max-width:100%}
      .runPlan summary{cursor:pointer}
      .routeChoices .hint{background:var(--active);color:var(--blue);border-radius:10px;padding:10px 12px;margin:8px 0;white-space:pre-line;font-size:13px}
      @media(max-width:760px){.routing .bar{bottom:-16px}}
      @media(max-width:520px){
        .routing .pair{grid-template-columns:1fr}
        .routing .rate{grid-template-columns:repeat(2,minmax(0,1fr))}
        .routing .rate>div{grid-column:1/-1}
        .routing .bar small:empty{display:none}
        .routing .bar small:not(:empty){flex-basis:100%}
      }
      @media(max-width:600px){.emblem{width:48px;height:48px}.shortcuts button{padding:7px 8px}#box{padding:9px}}
      @media(max-height:600px){.emblem{display:none}}
    </style>
  </head>
  <body>
    <div id="shade"></div>
    <aside aria-label="工作空间">
      <header class="brand">
        <span class="mark"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" fill="none" aria-hidden="true"><g fill="#20211e"><path transform="rotate(0 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(14 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(28 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(42 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(70 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(84 12 36)" d="M10 35L10 4L16 4L12 35Z"/></g><path fill="#e34216" transform="rotate(56 12 36)" d="M10 35L10 0H17L12 35Z"/></svg></span><span class="grow">TokenFlow</span
        ><button id="collapse" data-i="panel" title="收起侧栏"></button>
      </header>
      <nav>
        <button id="new" data-i="edit">新对话</button
        ><button id="search" data-i="search">搜索项目和对话</button
        ><button id="prefs" data-i="sliders">项目偏好与记忆</button
        ><button id="library" data-i="library">资料空间</button
        ><a href="/desktop" target="_blank" rel="noopener" data-i="screen">桌面助手</a>
      </nav>
      <div id="tree">
        <div class="row section">
          <span class="grow">项目</span><button id="addProject" data-i="plus" title="新建项目"></button>
        </div>
        <nav id="projects"></nav>
      </div>
      <nav><button id="insights" data-i="chart">用量与效率</button><button id="routing" data-i="sliders">调度设置</button><button id="backup" data-i="archive">备份与恢复</button></nav>
      <footer>
        <a href="/classic" data-i="settings">设置与经典控制台</a
        ><button id="desktopPrefs" title="快捷键与托盘" data-i="keyboard"></button
        ><button id="shutdown" title="退出本机 TokenFlow 服务" data-i="power"></button>
      </footer>
    </aside>
    <main class="empty">
      <header>
        <button id="toggle" data-i="panel" title="切换侧栏"></button
        ><span id="projectTrail" class="clip" hidden></span
        ><strong id="title" class="grow clip">新对话</strong
        ><button id="topFiles" data-i="folder"><span class="wide">项目资料</span></button
        ><button id="topNew" data-i="edit" title="新对话"></button>
      </header>
      <div id="banner" class="error" role="alert" hidden></div>
      <button id="jump" data-i="up" hidden>回到底部</button>
      <div id="scroll"><div class="column" id="feed" role="log"></div></div>
      <div id="dock" class="column">
        <div id="intro">
          <div class="emblem"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" fill="none" aria-hidden="true"><g fill="#20211e"><path transform="rotate(0 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(14 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(28 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(42 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(70 12 36)" d="M10 35L10 4L16 4L12 35Z"/><path transform="rotate(84 12 36)" d="M10 35L10 4L16 4L12 35Z"/></g><path fill="#e34216" transform="rotate(56 12 36)" d="M10 35L10 0H17L12 35Z"/></svg></div><h1>今天想完成什么？</h1>
          <button id="here" data-i="folder">
            <span id="projectName" class="clip">选择项目</span><span data-i="down"></span>
          </button>
        </div>
        <div id="box">
          <div id="editHint" hidden>修改后将作为新消息发送，原对话保留。请核对当前模型和资料范围。</div>
          <div id="chips" class="row"></div>
          <textarea
            rows="2"
            id="prompt"
            aria-label="消息"
            placeholder="描述任务，输入 @ 引用资料，或粘贴截图"
          ></textarea>
          <div id="tools" class="row">
            <button id="attach" data-i="plus" title="添加文件、资料和模板"></button>
            <button id="strategy" data-i="sliders" title="上下文与端云协作">
              <span id="strategyName">精简</span>
            </button>
            <div class="grow"></div>
            <button id="model" class="model">
              <span class="clip" id="modelName">本地检索</span><span data-i="down"></span>
            </button>
            <button id="effort"><span id="effortName">自动</span><span data-i="down"></span></button>
            <button id="stop" hidden>停止</button
            ><button id="send" data-i="up" title="发送 (Enter)" disabled></button>
          </div>
        </div>
        <div id="under" class="row">
          <button id="scope" data-i="folder"><span class="clip" id="scopeName">项目资料</span></button
          ><span id="route" class="grow">仅本机</span><button id="workflow" title="单次使用经典控制台的固定角色配置">按角色分工</button><button id="preview" data-i="eye">预览上下文</button>
        </div>
        <div class="shortcuts">
          <button id="import" data-i="upload">导入资料</button
          ><button id="templates" data-i="layout">套用模板</button
          ><button id="pick" data-i="spark">选择模型</button>
        </div>
      </div>
    </main>
    <input type="file" id="upload" multiple hidden /><input type="file" id="restore" accept=".zip" hidden />
    <dialog id="modal">
      <header>
        <h2 class="grow" id="heading"></h2>
        <button id="close" data-i="x" title="关闭"></button>
      </header>
      <div id="body"></div>
      <p id="problem" class="error" role="alert"></p>
    </dialog>
    <div id="notice" role="status" hidden></div>
    <script>
      "use strict";
      const paths = {
        keyboard: "M2 5h20v14H2zM6 9h.01M10 9h.01M14 9h.01M18 9h.01M6 12h.01M10 12h.01M14 12h.01M18 12h.01M8 15h8",
        chart: "M4 4v16h16M9 15v-4M14 15V5M19 15V8",
        more: "M5 12h.01M12 12h.01M19 12h.01",
        power: "M12 2v10M7 5a9 9 0 1 0 10 0",
        terminal: "M5 6l6 6-6 6m8 0h6",
        panel: "M4 3h16q1 0 1 1v16q0 1-1 1H4q-1 0-1-1V4q0-1 1-1M9 3v18",
        edit: "M12 5H5a2 2 0 00-2 2v12a2 2 0 002 2h12a2 2 0 002-2v-7M17 3l4 4-10 10H7v-4z",
        search: "M17 10a7 7 0 11-14 0 7 7 0 0114 0m-2 5 6 6",
        folder: "M3 5h7l2 3h9v12H3z",
        library: "M4 4v16M8 4v16M12 5v15M16 4l5 15",
        screen: "M2 4h20v13H2zM12 17v4m-4 0h8",
        plus: "M5 12h14M12 5v14",
        archive: "M3 4h18v4H3zM5 8v12h14V8m-9 4h4",
        settings: "M4 7h5m4 0h7M4 17h10m4 0h2M13 7a2 2 0 11-4 0 2 2 0 014 0m5 10a2 2 0 11-4 0 2 2 0 014 0",
        down: "M7 10l5 5 5-5",
        up: "M12 20V4m-7 7 7-7 7 7",
        sliders: "M3 6h5m4 0h9M8 4v4h4V4zM3 17h10m4 0h4m-8-2v4h4v-4z",
        eye: "M2 12Q12 -3 22 12 12 27 2 12M15 12a3 3 0 11-6 0 3 3 0 016 0",
        upload: "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
        layout: "M3 4h18v16H3zM3 9h18M10 9v11",
        spark: "M10 4q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9M19 2v6m-3-3h6",
        x: "M6 6l12 12M18 6 6 18",
        copy: "M8 8h12v13H8zM4 16V4h12",
        file: "M5 2h9l5 5v15H5zM14 2v6h5M9 13h6m-6 4h5",
        check: "M4 12l5 5L20 6",
        download: "M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4",
        trash: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15",
        chat: "M3 4h18v13H9l-6 4z",
      };
      const $ = (id) => document.getElementById(id),
        main = document.querySelector("main"),
        modal = $("modal"),
        body = $("body"),
        promptBox = $("prompt");
      function el(tag, text = "", cls = "") {
        const n = document.createElement(tag);
        n.className = cls;
        n.textContent = text;
        return n;
      }
      function icon(id) {
        const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"),
          p = document.createElementNS(s.namespaceURI, "path");
        s.setAttribute("viewBox", "0 0 24 24");
        s.setAttribute("aria-hidden", "true");
        p.setAttribute("d", paths[id]);
        if (id === "more") p.setAttribute("stroke-width", "3");
        s.append(p);
        return s;
      }
      document.querySelectorAll("[data-i]").forEach((n) => {
        n.prepend(icon(n.dataset.i));
        if (n.title) n.setAttribute("aria-label", n.title);
      });
      function btn(label, ic, fn, cls = "") {
        const b = el("button", "", cls);
        if (ic) b.append(icon(ic));
        b.append(el("span", label, "clip"));
        b.title = label;
        b.onclick = guard(fn);
        return b;
      }
      function err(e) {
        const n = $(modal.open ? "problem" : "banner");
        n.hidden = false;
        n.textContent = e.message || String(e);
      }
      const guard = (fn) => async (ev) => {
        try {
          await fn(ev);
        } catch (e) {
          err(e);
        }
      };
      const on = (id, fn) => ($(id).onclick = guard(fn));
      let timer;
      function toast(t) {
        $("notice").textContent = t;
        $("notice").hidden = false;
        clearTimeout(timer);
        timer = setTimeout(() => ($("notice").hidden = true), 3200);
      }
      function show(t, ...nodes) {
        $("heading").textContent = t;
        $("problem").textContent = "";
        body.replaceChildren(...nodes);
        if (!modal.open) modal.showModal();
        modal.scrollTop = 0;
      }
      on("close", () => modal.close());
      async function api(action, args = {}) {
        const r = await fetch(action === "shutdown" ? "/api/shutdown" : "/api/studio/" + action, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-TokenFlow-Token": "__TOKENFLOW_SESSION_TOKEN__" },
          body: JSON.stringify(args),
        });
        let data;
        try {
          data = await r.json();
        } catch {
          throw Error("服务返回异常，请检查文件大小或重启 TokenFlow。");
        }
        if (!r.ok || data.error) throw Error(data.error || "请求失败，请刷新后重试");
        return data;
      }
      on("shutdown", async () => {
        idle();
        if (!confirm("退出本机 TokenFlow 服务？所有页面都会断开，其他窗口正在处理的任务可能中断。")) return;
        const result = await api("shutdown");
        if (result.status !== "shutting_down") throw Error("没有收到退出确认，请检查服务状态。");
        const done = el("main");
        done.append(el("p", "已请求退出本机 TokenFlow 服务。现在可以关闭此页面。", "column"));
        document.body.replaceChildren(done);
      });
      const mobile = () => matchMedia("(max-width:760px)").matches;
      const fold = () => document.body.classList.add("collapsed");
      if (mobile()) fold();
      on("toggle", () => document.body.classList.toggle("collapsed"));
      on("collapse", fold);
      on("shade", fold);
      const offline = {
        id: "offline",
        name: "本地检索",
        models: [],
        efforts: [],
        available: true,
        note: "仅返回原文摘录，不调用生成模型。",
      };
      const smart = {
        id: "smart",
        name: "自动 · 跨模型分工",
        local: false,
        available: true,
        note: "输入任务后按发送，先选择本轮允许使用的模型并核对资料。确认后，程序按步骤分配模型。云端调用可能产生费用。只想在电脑上运行，请选「自动 · 仅本地」。",
      };
      let pending = "",
        noMemory = false,
        noFiles = false;
      let s = { projects: [], chats: [], files: [], messages: [], project: "", chat: "" },
        providers = [offline],
        provider = "offline",
        model = "auto",
        effort = "auto",
        mode = "compact",
        refine = false,
        template = "",
        files = new Set(),
        busy = "",
        serial = 0;
      const drafts = new Map(),
        key = () => s.project + "/" + s.chat,
        projectName = () => s.projects.find((p) => p.id === s.project)?.name || "项目",
        current = () =>
          providers.find((p) => p.id === provider) || { ...offline, name: "渠道不可用", available: false };
      function idle() {
        if (busy) throw Error("请等待当前操作完成。");
      }
      async function run(label, fn) {
        idle();
        busy = label;
        $("banner").hidden = true;
        paint();
        try {
          return await fn();
        } finally {
          busy = "";
          paint();
        }
      }
      function resize() {
        promptBox.style.height = "auto";
        promptBox.style.height = promptBox.scrollHeight + "px";
        $("send").disabled = !!busy || !s.project || !promptBox.value.trim() || !current().available;
      }
      async function load(project = s.project, chat = s.chat, reset = false) {
        const seq = ++serial,
          data = await api("state", { project, chat });
        if (seq !== serial) return;
        const changed = reset || data.project !== s.project || data.chat !== s.chat;
        let saved;
        if (changed && localStorage.getItem("tf-route-" + data.project)) {
          try {
            const candidate = JSON.parse(localStorage.getItem("tf-route-" + data.project));
            await catalog();
            if (seq !== serial) return;
            const route = providers.find((p) => p.id === candidate.provider);
            if (!route?.available || route.local !== candidate.local || route.name !== candidate.name)
              throw Error("渠道已变更");
            saved = candidate;
          } catch {
            if (seq !== serial) return;
            err(Error("无法恢复项目模型，当前仅本地检索。请重新选择渠道。"));
          }
        }
        if (changed) {
          $("editHint").hidden = true;
          drafts.set(key(), { text: promptBox.value, files, noFiles, noMemory });
          s = data;
          const d = reset ? null : drafts.get(key());
          promptBox.value = d?.text || "";
          files = d?.files || new Set();
          noFiles = !!d?.noFiles;
          noMemory = !!d?.noMemory;
          template = localStorage.getItem("tf-template-" + s.project) || "";
          provider = saved?.provider || "offline";
          model = saved?.model || "auto";
          effort = saved?.effort || "auto";
          refine = false;
          mode = "compact";
        } else s = data;
        for (const id of files) if (!s.files.some((f) => f.id === id)) unselect(id);
        if (template && !s.files.some((f) => f.id === template)) {
          template = "";
          localStorage.removeItem("tf-template-" + s.project);
        }
        sessionStorage.setItem("tf-view", JSON.stringify([s.project, s.chat]));
        localStorage.setItem("tf-latest-project", s.project);
        paint();
        bottom();
      }
      async function go(project, chat = "") {
        idle();
        modal.close();
        $("banner").hidden = true;
        if (mobile()) fold();
        await load(project, chat);
        if (!mobile()) promptBox.focus();
      }
      function bottom() {
        $("scroll").scrollTop = $("scroll").scrollHeight;
      }
      function prose(text) {
        const n = el("div", "", "prose");
        text.split(/```/).forEach((part, i) => {
          if (i % 2) {
            const pre = el("pre", part.replace(/^[\w.+#-]*\n/, ""));
            n.append(
              pre,
              btn("复制代码", "copy", () => copy(pre.textContent)),
            );
            return;
          }
          for (const block of part.split(
            /(^[^\n]*\|[^\n]*\n[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*\|[-|: \t]*(?:\n[^\n]*\|[^\n]*)*)/gm,
          )) {
            const rows = block.split("\n");
            if (
              rows.length >= 2 &&
              rows[0].includes("|") &&
              /^[ \t|:]*---[-|: \t]*$/.test(rows[1]) &&
              rows[1].includes("|")
            ) {
              const frame = el("div", "", "table-wrap"),
                table = el("table");
              rows.forEach((line, j) => {
                if (j === 1) return;
                const tr = el("tr");
                for (const cell of line
                  .trim()
                  .replace(/^\||\|$/g, "")
                  .split("|"))
                  tr.append(el(j ? "td" : "th", cell.trim()));
                table.append(tr);
              });
              frame.append(table);
              n.append(frame);
              continue;
            }
            for (const bit of block.split(/(^#{1,6} [^\n]+|\*\*[^\n]+?\*\*|`[^`\n]+`|\*[^*\s][^*\n]*\*)/gm)) {
              if (/^#{1,6} /.test(bit)) n.append(el("h3", bit.replace(/^#+ /, "")));
              else if (bit.startsWith("**") && bit.endsWith("**")) n.append(el("strong", bit.slice(2, -2)));
              else if (/^\*[^*\s][^*\n]*\*$/.test(bit)) n.append(el("em", bit.slice(1, -1)));
              else if (bit.startsWith("`") && bit.endsWith("`")) n.append(el("code", bit.slice(1, -1)));
              else n.append(bit);
            }
          }
        });
        return n;
      }
      async function copy(t) {
        await navigator.clipboard.writeText(t);
        toast("已复制");
      }
      function details(m = {}) {
        const n = el("details"),
          sources = Array.isArray(m.sources) ? m.sources : [],
          steps = Array.isArray(m.steps) ? m.steps : [];
        if (m.usage)
          n.append(
            el(
              "div",
              "服务报告输入 " +
                (m.usage.prompt_tokens ?? "—") +
                "，输出 " +
                (m.usage.completion_tokens ?? "—") +
                " tokens",
            ),
          );
        const label =
          m.provider === "offline" ? "本地检索" : [m.provider, m.model, m.effort].filter(Boolean).join(" · ");
        const metrics = m.workflow_metrics;
        const receipt = metrics?.model_calls === 0 ? "0 次模型调用" : metrics?.model_count > 0
          ? metrics.model_count + " 个模型 · " + metrics.model_calls + " 次调用" +
            (metrics.parallel_batches ? " · " + metrics.parallel_batches + " 组并行" : "") +
            (metrics.reused_steps ? " · 复用 " + metrics.reused_steps + " 步" : metrics.candidate_reused ? " · 仅复核" : "") +
            (metrics.estimated_cost != null && metrics.priced_calls === metrics.model_calls
              ? " · 约 " + Number(metrics.estimated_cost.toPrecision(4)) + " " + metrics.currency : "")
          : "";
        n.prepend(
          el(
            "summary",
            label + "  ·  " + sources.length + " 处引用  ·  " +
              (receipt || (m.workflow_id ? "起始材料约 " : "预计输入 ") + (m.input_tokens ?? "—") + " tokens"),
          ),
        );
        n.append(
          el(
            "div",
            "全文基准 " +
              (m.original_tokens ?? "—") +
              " tokens。仅估算正文，不代表账单。\n" +
              steps.join("\n"),
          ),
        );
        if (m.workflow_id || m.workflow_metrics) {
          for (const step of Array.isArray(m.workflow_steps) ? m.workflow_steps : []) {
            const section = el("details");
            const origin = step.depends_on?.length && Array.isArray(step.depends_on) ? "承接 " + step.depends_on.join("、") : "";
            section.append(el("summary", [step.id, step.reused ? "已复用" : step.status, origin, step.route_label, step.instruction].filter(Boolean).join(" · ")),
              el("p", "阶段输出摘录，完整记录见经典控制台。", "muted"),
              el("div", step.output || "没有阶段输出", "wrap"));
            n.append(section);
          }
          const link = el("a", "打开经典控制台查看任务记录 ↗");
          link.href = "/classic";
          link.target = "_blank";
          link.rel = "noopener";
          if (m.workflow_id) n.append(link);
        }
        sources.forEach((source, i) => {
          const title = "[" + (i + 1) + "] " + source,
            excerpt = m.excerpts?.[i];
          if (!excerpt) {
            n.append(el("div", title, "citation"));
            return;
          }
          const ref = el("details", "", "citation");
          ref.append(el("summary", title), el("p", excerpt));
          n.append(ref);
        });
        return n;
      }
      function editQuestion(text) {
        idle();
        if (promptBox.value.trim() && promptBox.value !== text && !confirm("用这条提问替换未发送的草稿？"))
          return;
        promptBox.value = text;
        $("editHint").hidden = false;
        resize();
        promptBox.focus();
        promptBox.setSelectionRange(text.length, text.length);
      }
      function message(m) {
        if (m.role === "user") {
          const row = el("div", "", "question"),
            tools = el("div", "", "row actions");
          row.append(el("div", m.content, "message user"));
          if (!busy) {
            tools.append(
              btn("复制提问", "copy", () => copy(m.content)),
              btn("重新编辑", "edit", () => editQuestion(m.content)),
            );
            row.append(tools);
          }
          return row;
        }
        const a = el("article", "", "message"),
          tools = el("div", "", "row actions");
        a.append(prose(m.content));
        if (m.meta) a.append(details(m.meta));
        tools.append(
          btn("复制", "copy", () => copy(m.content)),
          btn("按模板导出", "download", () => templates(m.content)),
          btn("存为项目偏好", "sliders", () => preferences(m.content)),
          btn("记为项目记忆", "plus", () => editMemory({ text: m.content })),
        );
        if (m.meta?.workflow_metrics?.model_count && !m.meta.workflow_metrics.candidate_reused && m.meta.workflow_id)
          tools.append(btn("评价分工", "check", () => rateSteps(m)));
        if (m === s.messages.at(-1) && m.meta?.resume_id && m.meta.resume_args)
          tools.prepend(btn("继续未完成步骤", "up", () => resumeTask(m), "solid"));
        a.append(tools);
        return a;
      }
      function manage(project, chat) {
        idle();
        const kind = chat ? "对话" : "项目",
          name = chat ? chat.title : project.name;
        const target = chat ? { project: project.id, chat: chat.id } : { project: project.id };
        const input = el("input");
        input.value = name;
        input.maxLength = 100;
        input.setAttribute("aria-label", kind + "名称");
        const save = btn(
          "保存名称",
          "check",
          async () => {
            idle();
            if (!input.value.trim()) throw Error("请填写" + kind + "名称");
            await api("rename", { ...target, name: input.value.trim() });
            await load();
            modal.close();
          },
          "solid",
        );
        input.onkeydown = (e) => {
          if (e.key === "Enter" && !e.isComposing) save.click();
        };
        const controls = el("div", "", "row confirm-actions");
        controls.append(save);
        if (chat || project.id !== "default")
          controls.append(
            btn(
              "删除" + kind,
              "trash",
              async () => {
                idle();
                const warning = chat ? "将删除整段对话。" : "将删除该项目的全部对话、资料、模板和偏好。";
                if (
                  !confirm(
                    "永久删除" +
                      kind +
                      "「" +
                      name +
                      "」？" +
                      warning +
                      "此操作无法撤销，已有备份可能仍保留内容。",
                  )
                )
                  return;
                await api("delete", { ...target, confirm: true });
                const currentItem = project.id === s.project && (!chat || s.chat === chat.id);
                const prefix = project.id + "/";
                if (!chat) {
                  localStorage.removeItem("tf-route-" + project.id);
                  localStorage.removeItem("tf-template-" + project.id);
                }
                await load(currentItem && !chat ? "default" : s.project, currentItem ? "" : s.chat);
                for (const k of drafts.keys())
                  if (chat ? k === prefix + chat.id : k.startsWith(prefix)) drafts.delete(k);
                modal.close();
                toast(kind + "已删除");
              },
              "error",
            ),
          );
        show("管理" + kind, input, controls);
        if (!chat && project.id === "default")
          body.append(el("p", "默认项目可以重命名，不能删除。", "muted"));
        input.focus();
        input.select();
      }
      function treeRow(project, chat, active) {
        const row = el(
          "div",
          "",
          "row tree-row " + (chat ? "conversation" : "project") + (active ? " active" : ""),
        );
        const title = chat ? chat.title : project.name;
        const open = btn(
          title,
          chat ? "" : "folder",
          () => go(project.id, chat?.id || ""),
          "grow" + (chat ? " thread" : ""),
        );
        if (active) open.setAttribute("aria-current", "page");
        const label = "管理" + (chat ? "对话" : "项目") + "「" + title + "」";
        const menu = btn(label, "more", () => manage(project, chat), "manage");
        menu.setAttribute("aria-label", label);
        row.append(open, menu);
        return row;
      }
      function paint() {
        const name = projectName(),
          tree = $("projects");
        tree.replaceChildren();
        for (const p of s.projects) {
          const active = p.id === s.project;
          tree.append(treeRow(p, null, active && !s.chat));
          if (active) for (const c of s.chats) tree.append(treeRow(p, c, c.id === s.chat));
        }
        $("jump").hidden = true;
        $("projectTrail").hidden = !s.chat;
        $("projectTrail").textContent = name;
        $("projectName").textContent = name;
        $("title").textContent = s.chats.find((c) => c.id === s.chat)?.title || "新对话";
        main.classList.toggle("empty", !s.messages.length && !busy);
        $("feed").replaceChildren(...s.messages.map(message));
        if (busy) {
          if (busy === "处理中…") $("feed").append(message({ role: "user", content: promptBox.value }));
          if (busy === "处理中…") {
            $("feed").append(liveStage, liveText);
          } else $("feed").append(el("p", busy, "muted"));
        }
        promptBox.readOnly = !!busy;
        $("stop").hidden = !pending;
        $("send").hidden = !!pending;
        $("chips").replaceChildren();
        if (s.memories?.length && provider !== "offline")
          $("chips").append(btn(noMemory ? "本轮记忆已关闭" : "项目记忆 · " + s.memories.length,
            "spark", () => memories(), "chip"));
        for (const f of s.files) {
          if (!noFiles && files.has(f.id))
            $("chips").append(
              btn(
                f.name + " ×",
                "file",
                () => {
                  unselect(f.id);
                  paint();
                },
                "chip",
              ),
            );
          if (template === f.id)
            $("chips").append(btn("模板 · " + f.name + " ×", "layout", () => saveTemplate(""), "chip"));
        }
        $("scopeName").textContent = noFiles
          ? "不检索资料"
          : files.size
            ? "已选 " + files.size + " 份"
            : "自动检索 " + s.files.filter((f) => f.id !== template).length + " 份";
        $("scope").title = name + " · " + $("scopeName").textContent + "，点击调整资料范围";
        $("route").classList.toggle("cloud", provider !== "offline" && !current().local);
        $("route").textContent =
          provider === "offline"
            ? "仅摘录原文 · 选择模型可生成回答"
            : provider === "smart" ? "发送前选择候选模型并确认外发范围"
            : current().name + (current().local ? " · 本机生成" : " · 可能发往云端");
        $("model").title =
          current().name + " · " + (model === "auto" ? "自动选择模型" : model) + " · 点击切换";
        $("strategyName").textContent = mode === "full" ? "全文" : refine ? "精选" : "精简";
        $("modelName").textContent = model === "auto" ? current().name : model;
        $("effort").hidden = !current().efforts?.some((v) => v !== "auto");
        $("effortName").textContent = effortLabel(effort);
        resize();
      }
      function fresh() {
        idle();
        if (!s.chat) {
          if (mobile()) fold();
          promptBox.focus();
          return;
        }
        return go(s.project);
      }
      on("new", fresh);
      on("topNew", fresh);
      function create() {
        const input = el("input");
        input.placeholder = "项目名称";
        input.maxLength = 100;
        const save = btn(
          "创建项目",
          "plus",
          async () => {
            idle();
            if (!input.value.trim()) throw Error("请输入项目名称");
            await go((await api("project", { name: input.value.trim() })).id);
          },
          "solid",
        );
        input.onkeydown = (e) => {
          if (e.key === "Enter" && !e.isComposing) save.click();
        };
        show("新建项目", input, save);
        input.focus();
      }
      on("addProject", create);
      on("here", () => {
        const list = el("div", "", "stack");
        for (const p of s.projects)
          list.append(btn(p.name, p.id === s.project ? "check" : "folder", () => go(p.id)));
        show("选择项目", list, btn("新建项目", "plus", create));
      });
      on("search", () => {
        const q = el("input"),
          hits = el("div", "", "stack"),
          only = check("仅当前项目", false);
        q.placeholder = "搜索项目、记忆、资料正文和历史消息";
        q.maxLength = 512;
        let version = 0,
          t;
        const search = () => {
          clearTimeout(t);
          const v = ++version;
          t = setTimeout(
            guard(async () => {
              const data = await api("search", {
                query: q.value,
                project: only.firstChild.checked ? s.project : "",
              });
              if (v !== version) return;
              hits.replaceChildren();
              if (!data.hits.length) hits.append(el("p", "没有匹配结果", "muted"));
              for (const h of data.hits) {
                const b = btn(h.title, h.file ? "file" : h.chat ? "chat" : "folder", async () => {
                  await go(h.project, h.chat || "");
                  if (h.file) await read(h.file);
                  if (h.memory) memories(h.memory);
                });
                const p = s.projects.find((x) => x.id === h.project)?.name || "";
                hits.append(b, el("small", p + "  " + h.text, "item"));
              }
            }),
            180,
          );
        };
        q.oninput = only.onchange = search;
        show("搜索", q, only, hits);
        q.focus();
      });
      function check(label, value) {
        const l = el("label"),
          i = el("input");
        i.type = "checkbox";
        i.checked = value;
        l.append(i, " " + label);
        return l;
      }
      function option(label, values, value) {
        const l = el("label", label),
          sel = el("select");
        for (const [id, title] of values) sel.add(new Option(title, id));
        sel.value = value;
        l.append(sel);
        return l;
      }
      on("desktopPrefs", async () => {
        idle();
        const loading = el("p", "正在读取桌面设置…");
        show("快捷键与托盘", loading);
        const settings = await api("desktop_settings");
        if (modal.open && loading.isConnected) desktopSettings(settings);
      });
      function desktopSettings(data) {
        const tray = check("在 Windows 通知区域显示 TokenFlow", data.tray),
          hotkey = option("快速提问", [["", "关闭快捷键"], ...data.choices.map(k => [k, k])], data.hotkey),
          status = el("p", data.notice || "设置仅在本机服务运行期间生效。", "dataNote"),
          save = btn("应用桌面设置", "check", async () => {
            save.disabled = true;
            try {
              const next = await api("desktop_save", { tray: tray.firstChild.checked, hotkey: hotkey.lastChild.value });
              if (modal.open && save.isConnected) desktopSettings(next);
            } finally { save.disabled = false; }
          }, "solid");
        status.setAttribute("role", "status");
        tray.firstChild.disabled = hotkey.lastChild.disabled = save.disabled = !data.available;
        show("快捷键与托盘", el("p", "快捷键会在默认浏览器打开最近项目的新对话。不会读取剪贴板或自动发送。"),
          tray, hotkey, el("div", (data.tray_active ? "托盘已启用" : "托盘未启用") + " · " +
            (data.hotkey_active ? "快捷键已注册" : "快捷键未注册")), status, save);
      }
      on("insights", async () => {
        idle();
        const loading = el("p", "正在汇总本机调用…");
        show("用量与效率", loading);
        const d = await api("efficiency");
        if (!modal.open || !loading.isConnected) return;
        const totals = el("div", "", "totals"), rows = el("div");
        for (const [label, value] of [["服务报告 Token", d.complete ? d.tokens.toLocaleString() : "—"],
          ["调用次数", d.calls], ["标准任务通过验收", d.passed + " / " + (d.reviewed ?? d.runs)]]) {
          const n = el("div");
          n.append(el("strong", value), el("small", label));
          totals.append(n);
        }
        for (const m of d.models) {
          const row = el("div", "", "item"), line = el("div", "", "row"),
            meter = el("div", "", "meter"), bar = el("div");
          bar.style.width = (d.tokens ? 100 * m.tokens / d.tokens : 0) + "%";
          meter.append(bar);
          line.append(el("strong", m.model, "grow"), el("span", m.complete ? m.tokens.toLocaleString() + " Token" : "用量未知"));
          row.append(line, meter, el("small", m.calls + " 次调用 · " + m.complete + " 次返回用量 · 累计 " +
            (m.duration_ms / 1000).toFixed(1) + " 秒", "dataNote"));
          rows.append(row);
        }
        const amount = Object.entries(d.costs).map(([k, v]) => Number(v.toPrecision(5)) + " " + k).join(" + ");
        show("用量与效率", el("p", "本机最近 100 个已结束的跨模型分工任务 · 所有项目", "dataNote"),
          totals, el("p", "本机计算 " + (d.calculate || 0) + " 次 · 单步生成 " + (d.direct || 0) + " 次 · 整答复用 " + (d.reuse || 0) + " 次"),
          el("p", "改派 " + d.retries + " 次 · 复用 " + d.reused + " 个步骤"),
          el("p", amount ? "有报价部分约 " + amount + "，覆盖 " + d.priced + " / " + d.calls + " 次调用。" : "暂无可估算的费用。"),
          el("p", "仅汇总有完整输入和输出用量的 " + d.complete + " 次调用。价格来自运行时单价，实际费用以服务账单为准。", "dataNote"),
          el("h3", d.models.length ? "各模型用量" : "尚无分工记录", "subhead"), rows,
          el("p", d.models.length ? "同名模型合并展示。并行步骤的累计耗时可能超过任务用时。" :
            "在对话框选择「自动 · 跨模型分工」，完成一次任务后回到这里。", "dataNote"),
          btn("调度设置", "sliders", () => routingSettings()),
          btn("清除当前项目的复用记录", "trash", async () => {
            if (!confirm("清除当前项目已保存的答案和分份提取索引？对话、任务记录和断点仍会保留。")) return;
            const result = await api("clear_results", { project: s.project, confirm: true });
            toast("已清除 " + result.cleared + " 条复用索引");
          }));
      });
      async function rateSteps(message) {
        idle();
        const meta = message.meta, run_id = meta.workflow_id;
        const rows = el("div");
        show("评价分工", el("p", "评价仅在本机影响该模型对同类、相近输入长度任务的排序。再次点击可撤回。", "dataNote"), rows);
        let working = false;
        async function update(args = {}) {
          if (working) return;
          working = true;
          try {
            const d = await api("routing_feedback", {run_id, ...args});
            if (!modal.open || !rows.isConnected) return;
            rows.replaceChildren();
            if (!d.items.length) rows.append(el("p", "这次任务没有可评价的新执行步骤。"));
            for (const item of d.items) {
              const step = item.index === -1 ? null : meta.workflow_steps?.[item.index],
                row = el("section", "", "item"), buttons = el("div", "", "row actions"),
                excerpt = el("details");
              excerpt.append(el("summary", step?.instruction || "查看回答"), el("div", step?.output || message.content, "wrap"));
              row.append(el("strong", [item.model, item.kind, item.group].join(" · ")), excerpt, buttons);
              for (const [vote, label] of [[1, "有帮助"], [-1, "需改进"]]) {
                const active = item.vote === vote;
                const b = btn(label, vote === 1 ? "check" : "x",
                  () => update({ index: item.index, vote: active ? 0 : vote }), "vote");
                b.setAttribute("aria-pressed", String(active));
                buttons.append(b);
              }
              rows.append(row);
            }
          } finally { working = false; }
        }
        await update();
      }
      on("routing", () => routingSettings());
      async function routingSettings(back) {
        idle();
        const loading = el("p", "正在读取本机调度设置…");
        show("调度设置", loading);
        const data = await api("routing_settings");
        if (modal.open && loading.isConnected) renderRouting(data, back);
      }
      function renderRouting(data, back, message = "") {
        const panel = el("div", "", "routing"),
          top = el("div", "", "pair"),
          strategy = option("跨模型分工策略", [
            ["balanced", "均衡"], ["cost", "成本优先"], ["quality", "质量优先"], ["manual", "按原计划"],
          ], data.strategy),
          currency = option("手工价格 · 每百万 Token", [["USD", "美元 USD"], ["CNY", "人民币 CNY"]], data.currency),
          hint = el("small"),
          flags = el("div", "", "flags"),
          failover = check("额度不足、服务不可用或规划格式错误时自动改派", data.failover),
          parallel = check("并行执行互不依赖的步骤", data.parallel),
          explore = check("允许在接近的候选中探索样本较少的模型", data.explore),
          managed = check("允许按需加载本地模型", data.allow_managed),
          head = el("div", "", "sectionHead"),
          bar = el("div", "", "bar"),
          notice = el("small", message);
        notice.setAttribute("role", "status");
        function explain() {
          const value = strategy.lastChild.value;
          hint.textContent = {
            balanced: "兼顾可用额度、价格和同类任务的历史表现。",
            cost: "在可用模型中优先降低预估费用。缺少单价时无法精确比价。",
            quality: "优先参考模型在同类任务中的表现，仍遵守额度限制。",
            manual: "沿用规划器的分配，额度不足时停止，不自动改派。",
          }[value];
          failover.hidden = value === "manual";
          explore.hidden = !["balanced", "quality"].includes(value);
        }
        strategy.lastChild.onchange = explain;
        explain();
        top.append(strategy, currency);
        managed.append(el("small", "评估任务规模和电脑负载后，再决定是否启动本机 Ollama 或 FreeToken。"));
        explore.append(el("small", "只影响已授权模型的排序，不增加调用。自动验收与人工评价分开统计。"));
        flags.append(failover, parallel, explore, managed);
        panel.append(top, hint, flags, head,
          el("small", "手工额度按渠道共用，留空表示不设限，填 0 暂停分配。输入与输出单价请成对填写或同时留空。"),
          el("small", "仅同步已启用的数据源。自动同步会访问对应服务，兼容接口读取已保存连接的 /models。"));
        const rows = [];
        function numeric(title, value, integer = false) {
          const label = el("label", title), input = el("input");
          input.type = "number";
          input.min = "0";
          input.step = integer ? "1" : "any";
          input.placeholder = integer ? "不设限" : "未知";
          input.value = value ?? "";
          label.append(input);
          return label;
        }
        function number(label) {
          const field = label.lastChild;
          if (!field.validity.valid || (field.value && field.step === "1" && !Number.isSafeInteger(field.valueAsNumber))) {
            field.closest("details").open = true;
            field.focus();
            throw Error(field.step === "1" ? "额度请填写非负整数。" : "单价请填写非负数。");
          }
          return field.value === "" ? null : field.valueAsNumber;
        }
        for (const c of data.channels) {
          const section = el("details"),
            summary = el("summary", c.name),
            pair = el("div", "", "pair"),
            quota = numeric("手工剩余额度 · Token", c.quota, true),
            source = option("自动同步来源", [
              ["off", "关闭同步"],
              ...(c.id === "native:codex" ? [["codex", "Codex 额度窗口"]] :
                [["openrouter", "OpenRouter 价格与额度"], ["deepseek", "DeepSeek 余额"], ["compatible", "兼容接口价格"]]),
            ], c.source);
          const balance = c.remaining == null ? "" : " · 同步剩余 " + c.remaining.toLocaleString() + " Token";
          summary.append(el("small", c.models.length + " 个模型" + balance));
          pair.append(source, quota);
          section.open = !rows.length;
          section.append(summary, pair);
          if (c.note) section.append(el("small", c.note));
          const models = c.models.map((m) => {
            const rate = el("div", "", "rate"), name = el("div", m.id),
              input = numeric("输入单价", m.input), output = numeric("输出单价", m.output);
            if (m.note) name.append(el("small", m.note));
            if (m.stats) name.append(el("small", m.stats));
            rate.append(name, input, output);
            section.append(rate);
            return () => {
              const price = { id: m.id, input: number(input), output: number(output) };
              if ((price.input == null) !== (price.output == null)) {
                section.open = true;
                (price.input == null ? input : output).lastChild.focus();
                throw Error("请补全输入与输出单价，或同时留空。");
              }
              return price;
            };
          });
          rows.push(() => {
            const value = number(quota);
            return { id: c.id, source: source.lastChild.value, quota: value,
              reset_quota: value !== (c.quota ?? null), models: models.map(read => read()) };
          });
          panel.append(section);
        }
        if (!rows.length) panel.append(el("p", "请先在经典控制台中添加模型连接。", "muted"));
        let dirty = false, working = false;
        const refresh = btn("立即同步", "down", () => update("routing_refresh", "已检查同步来源，详情见各渠道。")),
          reset = btn("清空学习记录", "trash", () => {
            if (confirm("清空全部模型的验收、输出长度统计和人工评价？此操作无法撤销。"))
              return update("routing_reset", "学习记录已清空。");
          }, "reset"),
          save = btn("保存设置", "check", () => update("routing_save", "调度设置已保存。"), "solid"),
          leave = btn(back ? "返回" : "关闭", "", () => {
            if (!dirty || confirm("放弃未保存的调度设置？")) return back ? back() : modal.close();
          });
        head.append(el("h3", "渠道和模型", "grow"), refresh);
        bar.append(notice, leave, save);
        panel.append(reset, bar);
        function disable() {
          refresh.disabled = reset.disabled = working || dirty;
          save.disabled = leave.disabled = working;
        }
        panel.oninput = panel.onchange = () => {
          dirty = true;
          notice.className = "";
          notice.textContent = "设置有改动，保存后可同步。";
          disable();
        };
        async function update(action, feedback) {
          if (working) return;
          notice.className = "";
          try {
            let payload = {};
            if (action === "routing_save") {
              payload = {strategy: strategy.lastChild.value, currency: currency.lastChild.value,
                allow_managed: managed.firstChild.checked, failover: failover.firstChild.checked,
                parallel: parallel.firstChild.checked, explore: explore.firstChild.checked,
                channels: rows.map(read => read())};
              if (payload.currency !== data.currency &&
                  payload.channels.some(c => c.models.some(m => m.input != null || m.output != null)) &&
                  !confirm("切换币种不会换算已填单价。确认使用新币种保存这些数字？")) return;
            }
            working = true;
            disable();
            panel.querySelectorAll("input,select").forEach(n => n.disabled = true);
            notice.textContent = action === "routing_refresh" ? "正在同步价格和额度…" : "正在保存…";
            const result = await api(action, payload);
            if (!modal.open || !panel.isConnected) return;
            if (action === "routing_save" && back) return back();
            renderRouting(result, back, feedback);
          } catch (e) {
            working = false;
            disable();
            panel.querySelectorAll("input,select").forEach(n => n.disabled = false);
            notice.className = "error";
            notice.textContent = e.message;
          }
        }
        show("调度设置", panel);
      }
      const effortLabel = (v) =>
        ({
          auto: "自动",
          none: "关闭",
          minimal: "最低",
          low: "低",
          medium: "中",
          high: "高",
          xhigh: "极高",
          max: "最高",
          ultra: "超高",
        })[v] || v;
      async function catalog() {
        const data = await api("catalog");
        providers = [offline, smart, ...data.providers.filter((p) => !["offline", "smart"].includes(p.id))];
      }
      async function choose() {
        idle();
        show("选择模型", el("p", "正在读取可用连接…"));
        try {
          await catalog();
        } catch (e) {
          err(e);
          body.append(
            btn("清除记忆并使用本地检索", "search", () => {
              localStorage.removeItem("tf-route-" + s.project);
              provider = "offline";
              model = effort = "auto";
              modal.close();
              paint();
            }),
          );
          return;
        }
        paint();
        if (!modal.open || $("heading").textContent !== "选择模型") return;
        const select = option(
            "运行方式",
            providers.map((p) => [p.id, p.name + (p.available ? "" : " · 待配置")]),
            current().id,
          ),
          panel = el("div"),
          remember = check(
            "在此浏览器记住本项目的运行方式和模型设置",
            !!localStorage.getItem("tf-route-" + s.project),
          );
        function refresh() {
          const p = providers.find((x) => x.id === select.lastChild.value),
            same = p.id === provider;
          const models = [...new Set(["auto", ...(p.models || [])])],
            efforts = [...new Set(["auto", ...(p.efforts || [])])];
          const m = option(
              "模型",
              models.map((v) => [v, v === "auto" ? "自动选择" : v]),
              same ? model : "auto",
            ),
            e = option(
              "推理等级",
              efforts.map((v) => [v, effortLabel(v)]),
              same ? effort : "auto",
            );
          const custom = el("input");
          custom.placeholder = "输入服务支持的模型 ID";
          custom.maxLength = 160;
          const single = !["offline", "smart"].includes(p.id);
          if (single) {
            m.lastChild.add(new Option("自定义模型…", "custom"));
            if (same && !models.includes(model)) {
              m.lastChild.value = "custom";
              custom.value = model;
            }
          }
          if (p.id === "omniroute") {
            m.lastChild.remove(0);
            if (!m.lastChild.value) m.lastChild.selectedIndex = 0;
          }
          m.lastChild.onchange = () => {
            const chosen = m.lastChild.value;
            custom.hidden = chosen !== "custom";
            const levels = [...new Set(["auto", ...(p.effort_by_model?.[chosen] || p.efforts || [])])];
            const prev = e.lastChild.value;
            e.lastChild.replaceChildren(...levels.map((v) => new Option(effortLabel(v), v)));
            e.lastChild.value = levels.includes(prev) ? prev : "auto";
            e.hidden = levels.length < 2;
          };
          m.lastChild.onchange();
          const apply = btn(
            p.id === "smart" ? "使用跨模型分工" : "使用此模型",
            "check",
            () => {
              const v = custom.hidden ? m.lastChild.value : custom.value.trim();
              if (!v) throw Error("请填写模型 ID");
              if (p.id === "omniroute" && v === "auto") throw Error("请明确选择网关模型");
              provider = p.id;
              if (provider === "smart") refine = false;
              model = v;
              effort = e.lastChild.value || "auto";
              if (remember.firstChild.checked && provider !== "offline") {
                localStorage.setItem(
                  "tf-route-" + s.project,
                  JSON.stringify({
                    provider,
                    model,
                    effort,
                    local: p.local,
                    name: p.name,
                  }),
                );
              } else localStorage.removeItem("tf-route-" + s.project);
              modal.close();
              paint();
              promptBox.focus();
            },
            "solid",
          );
          apply.disabled = !p.available;
          panel.replaceChildren(el("p", p.note || "", "muted"));
          if (single) panel.append(m, custom);
          panel.append(e, remember);
          const a = el("a", "连接设置 ↗");
          a.href = "/classic";
          a.target = "_blank";
          a.rel = "noopener";
          panel.append(
            el(
              "p",
              "未勾选时，切换对话或刷新后回到本地检索。勾选后，本项目可继续使用所选渠道。外部服务可能接收问题、对话和资料片段，请先预览。",
              "muted",
            ),
            apply,
            a,
          );
          if (p.id === "smart")
            panel.insertBefore(btn("调度设置", "sliders", () =>
              routingSettings(() => show("选择模型", select, panel))), a);
        }
        select.lastChild.onchange = refresh;
        show("选择模型", select, panel);
        refresh();
      }
      for (const id of ["model", "effort", "pick"]) on(id, choose);
      on("strategy", () => {
        const skip = check("不检索项目资料（仍含历史、偏好和所选模板样式）", noFiles),
          skipMemory = check("不带入项目记忆", noMemory),
          m = option(
            "资料与历史对话",
            [
              ["compact", "精简 · 本地检索相关段落"],
              ["full", "全文 · 保留资料和全部对话"],
            ],
            mode,
          ),
          r = check("本地模型精选原文", refine);
        m.lastChild.onchange = () => (r.firstChild.disabled = provider === "smart" || m.lastChild.value === "full");
        m.lastChild.onchange();
        skipMemory.hidden = !s.memories?.length;
        show(
          "上下文与端云协作",
          m,
          skip,
          skipMemory,
          r,
          el(
            "p",
            provider === "smart" ? "跨模型分工按上方范围准备起始材料，不使用单模型精选。"
              : "精选仅在精简生成且候选足够时使用本地模型，优先较轻的本机 Ollama，其次 FreeToken。需要完整上下文的任务可能自动改用全文。",
            "muted",
          ),
          btn(
            "应用",
            "check",
            () => {
              mode = m.lastChild.value;
              noFiles = skip.firstChild.checked;
              noMemory = skipMemory.firstChild.checked;
              refine = r.firstChild.checked;
              modal.close();
              paint();
            },
            "solid",
          ),
        );
      });
      function memories(focusId) {
        idle();
        const all = s.memories || [], list = el("div"),
          skip = check("在当前对话中不带入项目记忆", noMemory);
        skip.firstChild.onchange = () => { noMemory = skip.firstChild.checked; paint(); };
        let selected;
        for (const item of all) {
          const row = el("div", "", "item"), tools = el("div", "", "row actions");
          tools.append(el("span", item.pinned ? "固定" : "按相关性", "grow"),
            btn("编辑", "edit", () => editMemory(item)),
            btn("删除", "trash", async () => {
              idle();
              if (!confirm("删除这条项目记忆？已发送的对话和已有备份仍会保留原内容。")) return;
              const project = s.project;
              const result = await api("memory_delete", {project, id: item.id, confirm: true});
              if (s.project !== project) return;
              s.memories = result.memories;
              paint();
              if (modal.open && list.isConnected) memories();
            }));
          row.append(el("div", item.text, "wrap"), tools);
          if (focusId === item.id) selected = row;
          list.append(row);
        }
        const add = btn("添加记忆", "plus", () => editMemory({}), "solid");
        add.disabled = all.length >= 40;
        show("项目记忆 · " + projectName(),
          el("p", "固定的记忆随每次生成带入，其他记忆按相关性最多带入 3 条。发送前可核对内容。本地检索不使用记忆。", "dataNote"),
          skip, add, el("small", "  " + all.length + " / 40"), list);
        if (selected) {
          selected.style.background = "var(--active)";
          selected.scrollIntoView({block:"center"});
        }
      }
      function editMemory(item) {
        idle();
        const field = el("textarea", "", "memoryText"), count = el("small"),
          pin = check("固定到每次生成", !!item.pinned), bar = el("div", "", "row");
        field.rows = 6;
        field.placeholder = "例如，项目代号云杉，内部试用日期为 3 月 2 日。";
        field.value = item.text || "";
        const save = btn("保存记忆", "check", async () => {
          idle();
          save.disabled = true;
          const project = s.project;
          try {
            const result = await api("memory_save", {
              project, id: item.id, text: field.value.trim(), pinned: pin.firstChild.checked,
            });
            if (s.project !== project) return;
            s.memories = result.memories;
            paint();
            if (modal.open && field.isConnected) memories(item.id);
          } finally { save.disabled = false; }
        }, "solid");
        field.oninput = () => {
          const n = Array.from(field.value.trim()).length;
          count.textContent = n + " / 500";
          save.disabled = n < 1 || n > 500;
        };
        field.oninput();
        count.className = "grow";
        bar.append(count, save);
        show(item.id ? "编辑项目记忆" : "添加项目记忆",
          el("p", "请核对事实并移除敏感信息。记忆会随项目备份，也可能提供给你选定的外部模型。", "dataNote"), field, pin, bar);
        field.focus();
      }
      function preferences(text) {
        const input = el("textarea");
        input.value = text ?? s.instructions ?? "";
        input.rows = 9;
        input.style.border = "1px solid var(--line)";
        input.style.borderRadius = "10px";
        input.placeholder = "例如：先写结论，正文使用三级标题，图表注明数据来源。";
        const count = el("small");
        input.oninput = () => (count.textContent = Array.from(input.value).length + " / 4000");
        input.oninput();
        const save = btn(
          "保存项目偏好",
          "check",
          async () => {
            idle();
            if (Array.from(input.value).length > 4000) throw Error("请精简至 4000 字以内");
            await api("instructions", { project: s.project, text: input.value });
            await load();
            modal.close();
            toast("项目偏好已保存");
          },
          "solid",
        );
        show(
          "项目偏好 · " + projectName(),
          btn("项目记忆 · " + (s.memories?.length || 0), "spark", () => {
            if (input.value !== (text ?? s.instructions ?? "") && !confirm("放弃尚未保存的偏好修改？")) return;
            memories();
          }),
          el(
            "p",
            "保存后将替换当前偏好，后续生成时随上下文提供给模型。请检查内容并移除敏感信息。留空保存可清除。",
          ),
          input,
          count,
          el("p"),
          save,
        );
        input.focus();
      }
      on("prefs", () => preferences());
      function saveTemplate(id) {
        template = id;
        localStorage.setItem("tf-template-" + s.project, id);
        paint();
      }
      function download(d) {
        const bytes = Uint8Array.from(atob(d.data), (c) => c.charCodeAt(0)),
          url = URL.createObjectURL(new Blob([bytes])),
          a = el("a");
        a.href = url;
        a.download = d.name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      }
      function encode(file) {
        return new Promise((ok, fail) => {
          const r = new FileReader();
          r.onload = () => ok(r.result.split(",")[1]);
          r.onerror = () => fail(Error("文件读取失败"));
          r.readAsDataURL(file);
        });
      }
      function templates(text) {
        const list = el("div", "", "stack"),
          exporting = typeof text === "string";
        list.append(
          el(
            "p",
            exporting
              ? "选择 Word 或 PowerPoint 模板。PPT 用 Markdown 标题或 --- 分页。发送成品前，请检查旧图形、批注、备注和文字溢出。"
              : "导入 DOCX 或 PPTX 后可沿用版式。本浏览器会记住项目模板。默认只引用其样式，若还需正文，请在资料中勾选它。",
            "muted",
          ),
        );
        for (const f of s.files.filter((f) => f.style))
          list.append(
            btn(f.name, template === f.id ? "check" : "layout", async () => {
              if (exporting) {
                download(await api("export", { project: s.project, file: f.id, text }));
                modal.close();
              } else {
                unselect(f.id);
                saveTemplate(f.id);
                modal.close();
                promptBox.focus();
              }
            }),
          );
        if (!s.files.some((f) => f.style)) list.append(el("p", "项目还没有可用模板。"));
        if (!exporting && template)
          list.append(
            btn("取消项目模板", "x", () => {
              saveTemplate("");
              modal.close();
            }),
          );
        list.append(btn("导入模板", "upload", () => pickFiles("template")));
        show(exporting ? "按模板导出" : "项目模板", list);
      }
      on("templates", () => templates());
      async function read(file) {
        const project = s.project,
          d = await api("read", { project, file });
        show(
          d.name,
          el("div", d.text, "wrap"),
          el("p", d.style || "", "muted"),
          btn("下载原件", "download", async () => download(await api("download", { project, file }))),
          btn("返回资料空间", "folder", library),
        );
      }
      function unselect(id) {
        if (files.delete(id) && !files.size) noFiles = true;
      }
      function library() {
        const scope = el("div", "", "row confirm-actions");
        const auto = btn("自动检索项目", "folder", () => {
          files.clear();
          noFiles = false;
          paint();
          library();
        });
        const none = btn("不检索资料", "x", () => {
          files.clear();
          noFiles = true;
          paint();
          library();
        });
        const scopeInfo = el("p", "", "muted");
        function updateScope() {
          auto.classList.toggle("active", !noFiles && !files.size);
          none.classList.toggle("active", noFiles);
          scopeInfo.textContent = noFiles
            ? "不检索资料。对话、项目偏好和已选模板样式仍可进入上下文。"
            : files.size
              ? "仅检索勾选的 " + files.size + " 份资料。取消最后一项后停止检索。"
              : "自动检索项目资料，默认排除当前模板正文。勾选文件可缩小范围。";
        }
        scope.append(auto, none);
        updateScope();
        const list = el("div"),
          actions = el("div", "", "row");
        actions.append(
          btn("导入文件", "upload", () => pickFiles("library"), "solid"),
          btn("项目模板", "layout", () => templates()),
        );
        for (const f of s.files) {
          const row = el("div", "", "row item"),
            c = check("", !noFiles && files.has(f.id));
          c.firstChild.setAttribute("aria-label", "引用 " + f.name);
          c.onchange = () => {
            if (c.firstChild.checked) {
              if (noFiles) files.clear();
              files.add(f.id);
              noFiles = false;
            } else unselect(f.id);
            updateScope();
            paint();
          };
          const del = btn("移除", "trash", async () => {
            idle();
            if (!confirm("从当前项目永久移除「" + f.name + "」？已有对话和备份可能仍保留摘录或原件。"))
              return;
            await api("remove", { project: s.project, file: f.id });
            await load();
            library();
          });
          row.append(
            c,
            btn(f.name, f.style ? "layout" : "file", () => read(f.id), "grow"),
            del,
          );
          list.append(row);
        }
        if (!s.files.length) list.append(el("p", "还没有资料。可以导入文档、表格、文本或截图。"));
        show(
          "资料空间 · " + projectName(),
          actions,
          el("h3", "本次检索范围", "subhead"),
          scope,
          scopeInfo,
          el("p", "文件保存在本机。点击文件名检查正文和 OCR 结果。每个文件最多 20 MiB。", "muted"),
          list,
          btn("完成", "check", () => {
            modal.close();
            if (mobile()) fold();
            promptBox.focus();
          }),
        );
      }
      for (const id of ["library", "topFiles", "scope"]) on(id, library);
      on("attach", () =>
        show(
          "添加到项目",
          btn("上传文件或截图", "upload", () => pickFiles("attach")),
          btn("引用项目资料", "folder", library),
          btn("套用模板", "layout", () => templates()),
          el("p", "上传内容会保留在项目资料空间。也可拖放文件或粘贴截图。", "muted"),
        ),
      );
      let uploadKind = "attach";
      function pickFiles(kind) {
        idle();
        uploadKind = kind;
        $("upload").accept = kind === "template" ? ".docx,.pptx" : "";
        $("upload").click();
      }
      on("import", () => pickFiles("library"));
      async function upload(items, kind) {
        if (!items.length) return;
        modal.close();
        if (mobile()) fold();
        await run("正在本机解析资料…", async () => {
          const errors = [];
          for (const file of items)
            try {
              if (file.size > 20 * 1024 ** 2) throw Error("超过 20 MiB");
              const d = await api("upload", {
                project: s.project,
                name: file.name,
                data: await encode(file),
              });
              if (kind === "attach") {
                if (noFiles) files.clear();
                files.add(d.id);
                noFiles = false;
              }
              if (kind === "template" && d.style) saveTemplate(d.id);
            } catch (e) {
              errors.push(file.name + " · " + e.message);
            }
          await load();
          if (errors.length) throw Error(errors.join("。"));
        });
        if (kind === "library") library();
        else {
          toast(kind === "template" ? "已导入，请核对项目模板" : "已加入项目。可在资料空间核对识别文字。");
          promptBox.focus();
        }
      }
      $("upload").onchange = guard((e) => {
        const items = [...e.target.files];
        e.target.value = "";
        return upload(items, uploadKind);
      });
      promptBox.onpaste = guard((e) => {
        const items = [...e.clipboardData.files];
        if (items.length) {
          e.preventDefault();
          return upload(items, "attach");
        }
      });
      const box = $("box");
      box.ondragover = (e) => {
        e.preventDefault();
        box.classList.add("drag");
      };
      box.ondragleave = () => box.classList.remove("drag");
      box.ondrop = guard((e) => {
        e.preventDefault();
        box.classList.remove("drag");
        return upload([...e.dataTransfer.files], "attach");
      });
      async function backups() {
        idle();
        const actions = el("div", "", "row backup-actions"),
          panel = el("div", "正在读取本机备份…");
        actions.append(
          btn("备份当前项目", "download", async () => download(await api("backup", { project: s.project }))),
          btn("下载全部备份", "download", async () => download(await api("backup"))),
          btn("恢复 ZIP", "upload", () => $("restore").click()),
        );
        show(
          "备份与恢复",
          el(
            "p",
            "ZIP 含项目资料原件、对话和偏好，未加密。恢复会创建新项目，保留现有内容。建议在其他设备另存一份。",
            "muted",
          ),
          actions,
          el("h3", "本机自动备份", "subhead"),
          panel,
        );
        function render(data) {
          const toggle = btn(data.enabled ? "关闭自动备份" : "开启自动备份", "archive", async () => {
            toggle.disabled = true;
            try {
              render(await api("snapshots", { enabled: !data.enabled }));
            } finally {
              toggle.disabled = false;
            }
          });
          const controls = el("div", "", "row confirm-actions");
          controls.append(toggle, el("small", data.enabled ? "已开启" : "已关闭"));
          panel.replaceChildren(
            controls,
            el(
              "p",
              "开启后立即生成一份，此后项目内容变动时更新。仅保留最近 3 份，每份最多 64 MiB。关闭后保留已有副本。",
              "muted",
            ),
            el("small", data.path),
          );
          if (data.error) panel.append(el("p", data.error, "error"));
          if (!data.items.length) panel.append(el("p", "尚无自动备份。", "muted"));
          for (const item of data.items) {
            const row = el("div", "", "row item confirm-actions");
            const size =
              item.size < 1048576
                ? Math.ceil(item.size / 1024) + " KiB"
                : (item.size / 1048576).toFixed(1) + " MiB";
            row.append(
              el("div", item.time + " · " + size, "grow"),
              btn("下载", "download", async () => download(await api("download_snapshot", { id: item.id }))),
              btn("恢复", "archive", async () => {
                if (!confirm("将 " + item.time + " 的全部项目恢复为新副本？")) return;
                modal.close();
                await run("正在恢复备份…", async () => {
                  const d = await api("restore_snapshot", { id: item.id });
                  await load(d.project, "");
                  if (mobile()) fold();
                  toast("已恢复 " + d.projects + " 个项目");
                });
              }),
            );
            panel.append(row);
          }
          if (data.items.length && !data.enabled)
            panel.append(
              btn(
                "清空本机自动备份",
                "trash",
                async () => {
                  if (confirm("永久删除本机全部自动备份？已下载的 ZIP 和当前项目不受影响。"))
                    render(await api("clear_snapshots", { confirm: true }));
                },
                "error",
              ),
            );
        }
        try {
          render(await api("snapshots"));
        } catch (e) {
          panel.textContent = e.message;
          panel.classList.add("error");
        }
      }
      on("backup", backups);
      $("restore").onchange = guard(async (e) => {
        const f = e.target.files[0];
        e.target.value = "";
        if (!f) return;
        if (f.size > 64 * 1024 ** 2) throw Error("备份超过 64 MiB");
        modal.close();
        await run("正在恢复备份…", async () => {
          const d = await api("restore", { data: await encode(f) });
          await load(d.project, "");
          toast("已恢复 " + d.projects + " 个项目");
        });
      });
      function payload() {
        const text = promptBox.value.trim();
        if (!text) throw Error("请先输入问题。");
        return {
          project: s.project,
          chat: s.chat,
          text,
          provider,
          model,
          effort,
          mode,
          refine,
          no_files: noFiles,
          no_memory: noMemory,
          files: [...files],
          template,
        };
      }
      on("preview", () => previewMessage(false));
      async function previewMessage(sending) {
        idle();
        if (provider === "smart") return previewWorkflow(true);
        const p = payload();
        const loading = el("p", "正在本机检索…");
        show("预览上下文", loading);
        const d = await api("preview", p);
        if (!modal.open || !loading.isConnected) return;
        const confirmSend = () => {
          if (JSON.stringify(payload()) !== JSON.stringify(p)) throw Error("内容已变化，请重新预览。");
          modal.close();
          return submit({ ...p, memory_confirmation: d.memory_confirmation });
        };
        if (sending && !d.memory_confirmation && !d.meta.over_budget) return confirmSend();
        const proceed = btn("确认并发送", "up", confirmSend, "solid");
        proceed.disabled = !!d.meta.over_budget;
        proceed.hidden = !d.memory_confirmation;
        show(
          d.memory_confirmation ? "确认本轮项目记忆" : "预览上下文",
          el(
            "p",
            d.memory_confirmation ? "将向 " + current().name + " · " + model + " 提交下方问题与材料，含 " +
              d.meta.memory_count + " 条项目记忆。可在「上下文与端云协作」中关闭记忆。" :
              "本次预览未调用模型。以下为问题与候选上下文，精选可能进一步缩短内容。服务还可能加入自身指令。",
            "muted",
          ),
          details(d.meta),
          el("div", p.text + "\n\n" + d.content, "wrap"),
          proceed,
        );
      }
      const liveStage = el("p", "", "muted"),
        liveText = el("div", "", "message prose");
      liveStage.id = "liveStage";
      liveText.id = "liveText";
      function readingPosition() {
        const view = $("scroll");
        return view.scrollHeight - view.scrollTop - view.clientHeight < 52 ? null : view.scrollTop;
      }
      function watchProgress(id) {
        let active = true,
          timer;
        async function poll() {
          try {
            const d = await api("progress", { request_id: id });
            if (!active || pending !== id) return;
            const follow = readingPosition() === null;
            if (d.stage && liveStage.textContent !== d.stage) liveStage.textContent = d.stage;
            if (d.text && liveText.textContent !== d.text) liveText.textContent = d.text;
            if (follow) bottom();
          } catch {
            // The final send response remains authoritative if progress is unavailable.
          }
          if (active && pending === id) timer = setTimeout(poll, 500);
        }
        timer = setTimeout(poll, 500);
        return () => {
          active = false;
          clearTimeout(timer);
        };
      }
      on("stop", async () => {
        const id = pending;
        if (!id) return;
        const result = await api("cancel", { request_id: id });
        if (result.cancelled) {
          toast("已请求停止。外部服务仍可能继续处理和计费。");
          if (id === pending) $("stop").disabled = true;
        } else toast("任务已结束或尚未开始，请检查结果。");
      });
      on("workflow", () => previewWorkflow(false));
      function resumeTask(message) {
        idle();
        const last = s.messages[s.messages.indexOf(message) - 1];
        if (last?.role !== "user") throw Error("无法定位原始提问，请重新提交。");
        if (promptBox.value.trim() && promptBox.value.trim() !== last.content &&
            !confirm("使用原提问替换当前输入框中的草稿？")) return;
        const args = message.meta.resume_args;
        promptBox.value = last.content;
        resize();
        if ((noMemory && !args.no_memory) || (noFiles && !args.no_files) || (args.template || "") !== template ||
            JSON.stringify(args.files || []) !== JSON.stringify([...files])) {
          const previous = btn("预览原任务范围", "eye", () => previewPrevious());
          show("核对续跑范围",
            el("p", "原任务使用的资料、记忆或模板范围与当前选择不同。续跑将使用原任务的范围，确认前不会提交给模型。"),
            previous, btn("按当前范围从头预览", "edit", () => previewWorkflow(true, undefined, {restart: true})));
          return;
        }
        return previewPrevious();
        function previewPrevious() {
          return previewWorkflow(true, args.smart_ids, {
            resume_id: message.meta.resume_id, mode: args.mode, files: args.files, no_files: args.no_files,
            no_memory: !!args.no_memory, template: args.template,
            incremental: !!args.incremental, force_review: !!args.force_review,
          });
        }
      }
      async function previewWorkflow(dynamic, ids, resume = {}) {
        idle();
        const title = dynamic ? "跨模型自动分工" : "自动分工 · 固定角色";
        const settings = el("a", "配置角色、连接与预算，查看任务记录 ↗");
        settings.href = "/classic";
        settings.target = "_blank";
        settings.rel = "noopener";
        const routing = btn("调度设置", "sliders", () => routingSettings(() =>
          previewWorkflow(true, selected().length ? selected() : ids, resume)));
        routing.hidden = !dynamic;
        const choices = el("div", "", "routeChoices");
        const selected = () => Array.from(choices.querySelectorAll("input:checked"), i => i.value);
        if (!promptBox.value.trim()) {
          show(title, el("p", "先在对话框写下任务，再预览分工与起始材料。确认运行后，结果写回当前对话。"), routing, settings);
          return;
        }
        const original = payload(), p = { ...original, ...resume, smart: dynamic };
        if (ids) p.smart_ids = ids;
        const loading = el("p", dynamic ? "正在核对候选模型、额度与起始材料…" : "正在本机整理材料…");
        show(title, loading, settings);
        let d;
        try {
          d = await api("workflow_preview", p);
        } catch (e) {
          if (!modal.open || !loading.isConnected) return;
          loading.remove();
          body.prepend(routing);
          if (resume.resume_id) body.prepend(btn("按当前范围从头预览", "edit", () =>
            previewWorkflow(true, undefined, {restart: true})));
          if (resume.incremental) body.prepend(btn("返回普通分工", "edit", () => previewWorkflow(true, ids)));
          throw e;
        }
        if (!modal.open || !loading.isConnected) return;
        const candidates = dynamic ? d.candidates || [] : [];
        const calculate = d.task_path === "calculate", direct = d.task_path === "direct";
        const runPreview = async (reuse = false) => {
          idle();
          if (JSON.stringify(payload()) !== JSON.stringify(original)) throw Error("任务已变化，请重新预览。");
          if (!d.confirmation || start.disabled) throw Error("请先更新分工预览。");
          modal.close();
          await submit(reuse ? { ...p, reuse_id: d.reuse.id, confirmation: d.reuse.confirmation }
            : { ...p, confirmation: d.confirmation });
        };
        const start = btn(calculate ? "在本机计算" : direct ? "直接生成" : d.reuse ?
          (d.parts ? "重新合并并验收" : "重新生成并验收") : "按此配置运行", "up", () => runPreview());
        start.id = "workflowRun";
        start.disabled = !!d.meta.over_budget || !d.confirmation;
        const plan = el("div", "", "runPlan");
        plan.hidden = !dynamic;
        if (calculate) {
          plan.append(el("strong", "本机计算 · 0 次模型调用"),
            el("p", "只处理算式，不读取项目资料或对话历史，也不启动本地模型。"));
          show(title, plan, el("div", p.text, "wrap"), start);
          return;
        }
        const revise = changes => previewWorkflow(true, selected(), { ...resume, ...changes });
        if (dynamic) {
          plan.append(el("strong", direct ? "单步生成 · 预计 1 次调用" : d.parts ? "按份提取 · 合并验收" :
            d.resume_id ? "从断点继续" : "标准分工 · 独立验收"),
            el("p", (d.route_reason || "按需规划并验收。") + (direct ? "渠道失败时可能改派。" : ""), "dataNote"));
          if (direct) plan.append(btn("增加独立验收", "check", () => revise({force_review:true})));
          if (d.parts) {
            for (const item of d.parts) {
              if (!item.reused) {
                plan.append(el("div", item.name + (d.resume_id ? " · 见断点计划" : " · 重新提取")));
                continue;
              }
              const part = el("details");
              part.append(el("summary", item.name + " · 复用提取结果"), el("div", item.output, "wrap"));
              plan.append(part);
            }
            if (!d.resume_id) plan.append(btn("返回普通分工", "edit", () => revise({incremental:false})));
          } else if (!d.resume_id && !p.no_files && s.files.some(f => f.id !== p.template)) {
            plan.append(btn("按份提取", "eye", () => revise({incremental:true})),
              el("p", "适合反复修订的 1–3 份资料。首次逐份提取，再次处理只重提变动部分。每次合并后均用全文验收。", "dataNote"));
          }
          if (d.reuse) {
            const previous = el("details");
            previous.append(el("summary", "查看已验收答案 · " + new Date(d.reuse.at * 1000).toLocaleString()),
              el("div", d.reuse.answer, "wrap"));
            const reuse = btn("沿用原答案 · 0 次调用", "check", () => runPreview(true));
            reuse.id = "workflowReuse";
            reuse.disabled = start.disabled;
            plan.append(previous, el("p", "原任务调用 " + d.reuse.previous_calls + " 次" +
              (d.reuse.previous_tokens != null ? "，服务报告 " + d.reuse.previous_tokens + " Token" : "") +
              "。沿用时不会重新验收或外发材料。", "dataNote"), reuse);
          }
          if (!d.resume_id && !p.skip_reuse && (d.reuse || d.parts?.some(x => x.reused)))
            plan.append(btn("本轮全部重做", "edit", () => revise({skip_reuse:true})));
        }
        const refresh = btn("更新分工预览", "eye", () => previewWorkflow(true, selected(), { ...resume, resume_id: undefined }));
        refresh.hidden = true;
        if (dynamic) {
          const heading = el("div", "", "row");
          heading.append(el("strong", "本轮允许使用的模型", "grow"), routing);
          choices.append(heading);
          if (d.routing_notes?.length) choices.append(el("div", d.routing_notes.join("\n"), "hint"));
          if (d.resume_id) choices.append(btn("放弃复用，从头预览", "edit", () =>
            previewWorkflow(true, selected(), { ...resume, restart: true, resume_id: undefined })));
          choices.append(el("small", "只勾选允许接收本次材料的模型。可在结果中查看实际分配。"));
          for (const c of candidates) {
            const row = check(c.label, c.selected);
            row.firstChild.value = c.id;
            if (c.note) row.append(el("small", c.note));
            choices.append(row);
          }
          const initial = JSON.stringify(selected());
          const update = () => {
            const dirty = JSON.stringify(selected()) !== initial;
            refresh.hidden = !dirty;
            refresh.disabled = !selected().length;
            plan.hidden = dirty;
            start.disabled = dirty || refresh.disabled || !!d.meta.over_budget || !d.confirmation;
            start.hidden = dirty;
          };
          choices.onchange = update;
          update();
        }
        const materials = el("details");
        materials.append(el("summary", "展开本次任务与起始材料"), el("div", p.text + "\n\n" + d.content, "wrap"));
        const routes = d.routes.filter(line => !candidates.some(c => line === c.id + " · " + c.label));
        show(title,
          plan,
          el("p", d.mode + " · 最多 " + d.max_calls + " 次阶段调用。" +
            (dynamic ? "" : "本次使用经典控制台的固定角色配置，独立于对话框的模型选择和精选开关。")),
          choices, refresh, el("div", routes.join("\n"), "wrap"), settings,
          el("p", (d.local_only ? "按仅本地策略运行。" : "可能向云端或外部工具发送下方材料并产生费用。") +
            "规划和验收可能读取全部起始材料。多次调用的总输入可能更高。任务记录在经典控制台单独保存。"),
          el("p", "起始材料约 " + d.meta.input_tokens + " Token · 全文基准 " + d.meta.original_tokens + " Token"),
          el("div", d.meta.steps.join("\n"), "wrap"),
          materials, d.meta.over_budget ? el("p", "材料超过输入限制，请缩小范围或调整预算。") : start);
      }
      on("send", () => provider === "smart" ? previewWorkflow(true) :
        provider !== "offline" && s.memories?.length && !noMemory ? previewMessage(true) : submit(payload()));
      async function submit(p) {
        idle();
        pending = p.request_id = crypto.randomUUID();
        $("stop").disabled = false;
        liveStage.textContent = "处理中…";
        liveText.textContent = "";
        let position = null;
        try {
          await run("处理中…", async () => {
            bottom();
            const stopPolling = watchProgress(p.request_id);
            let d;
            try {
              d = await api(p.confirmation ? "workflow_send" : "send", p);
            } finally {
              position = readingPosition();
              stopPolling();
            }
            busy = "正在保存对话…";
            $("editHint").hidden = true;
            promptBox.value = "";
            drafts.delete(key());
            s.chat = d.chat;
            s.messages.push(
              { role: "user", content: p.text },
              { role: "assistant", content: d.answer, meta: d.meta },
            );
            await load();
          });
        } finally {
          pending = "";
          paint();
          if (position === null) bottom();
          else $("scroll").scrollTop = position;
          promptBox.focus({ preventScroll: true });
        }
      }
      promptBox.oninput = () => {
        if (!promptBox.value) $("editHint").hidden = true;
        resize();
      };
      $("scroll").onscroll = () => ($("jump").hidden = readingPosition() === null);
      on("jump", bottom);
      promptBox.onkeydown = (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          $("send").click();
        }
        if (
          e.key === "@" &&
          (!promptBox.selectionStart || /\s/.test(promptBox.value[promptBox.selectionStart - 1]))
        ) {
          e.preventDefault();
          library();
        }
      };
      document.addEventListener("keydown", (e) => {
        if (modal.open) return;
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          $("search").click();
        }
        if (e.key === "Escape") {
          if (mobile()) fold();
          $("banner").hidden = true;
        }
      });
      guard(async () => {
        const quick = location.hash === "#quick";
        const last = quick ? [localStorage.getItem("tf-latest-project") || "default", ""] :
          JSON.parse(sessionStorage.getItem("tf-view") || "[]");
        if (quick) history.replaceState(null, "", location.pathname);
        try {
          await load(...last);
        } catch (e) {
          if (!last.length) throw e;
          await load("", "");
        }
        if (quick || !mobile()) promptBox.focus();
      })();
    </script>
  </body>
</html>
'''
