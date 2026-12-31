class TerraDetectionsCard extends HTMLElement {
  constructor() {
    super();
    this._request = 0;
    this.attachShadow({ mode: "open" }).innerHTML = `
      <style>
        .content { padding: 16px; }
        .player { margin-bottom: 12px; }
        audio { display: block; margin-top: 6px; width: 100%; }
        audio[hidden] { display: none; }
        .scroll { overflow-x: auto; }
        table { border-collapse: collapse; width: 100%; text-align: start; }
        th, td { padding: 6px; text-align: start; }
        tr + tr, tbody tr:first-child { border-top: 1px solid var(--divider-color); }
        button { font: inherit; color: var(--primary-color); cursor: pointer; }
        .message { color: var(--secondary-text-color); }
      </style>
      <ha-card>
        <div class="content">
          <div class="player" hidden>
            <div class="status" role="status"></div>
            <audio controls preload="none" aria-label="BirdNET audio clip" hidden></audio>
          </div>
          <div class="history"></div>
        </div>
      </ha-card>`;
    this._player = this.shadowRoot.querySelector(".player");
    this._status = this.shadowRoot.querySelector(".status");
    this._audio = this.shadowRoot.querySelector("audio");
    this._history = this.shadowRoot.querySelector(".history");
    this._audio.addEventListener("error", () => {
      if (this._audio.error && this._audio.hasAttribute("src")) {
        this._unavailable();
      }
    });
  }

  setConfig(config) {
    if (!config.entity || !config.entity.startsWith("sensor.")) {
      throw new Error("Set entity to a Terra Station BirdNET detection history sensor.");
    }
    this._stop();
    this._config = config;
    this.shadowRoot.querySelector("ha-card").header =
      config.title ?? "Recent detections (24 h)";
    this._render();
  }

  set hass(hass) {
    const previous = this._hass?.states[this._config?.entity];
    this._hass = hass;
    if (previous !== hass.states[this._config?.entity]) this._render();
  }

  getCardSize() {
    return 4;
  }

  connectedCallback() {
    this._render();
  }

  disconnectedCallback() {
    this._stop();
  }

  _stop() {
    this._request++;
    this._player.hidden = true;
    this._audio.hidden = true;
    if (this._audio.hasAttribute("src")) {
      this._audio.removeAttribute("src");
      this._audio.load();
    }
  }

  _unavailable() {
    this._stop();
    this._player.hidden = false;
    this._status.textContent =
      "Clip unavailable. It may have expired on Terra, or this browser may not support FLAC.";
  }

  async _play(row, time) {
    this._stop();
    const request = this._request;
    this._player.hidden = false;
    this._status.textContent = `Loading clip: ${row.name} (${time})`;
    const entity = encodeURIComponent(this._config.entity);
    const ref = encodeURIComponent(row.clip_ref);
    try {
      const { path } = await this._hass.callWS({
        type: "auth/sign_path",
        path: `/api/terra/clip/${entity}/${ref}`,
        expires: 300,
      });
      if (request !== this._request) return;
      this._audio.src = path;
      this._audio.hidden = false;
      this._status.textContent = `${row.name} (${time})`;
      await this._audio.play();
    } catch (error) {
      if (request !== this._request) return;
      if (error.name === "NotAllowedError") {
        this._status.textContent = `Press play on the audio control: ${row.name} (${time})`;
      } else {
        this._unavailable();
      }
    }
  }

  _render() {
    if (!this._config || !this._hass) return;
    const state = this._hass.states[this._config.entity];
    this._history.replaceChildren();
    const message = (text) => {
      const paragraph = document.createElement("p");
      paragraph.className = "message";
      paragraph.textContent = text;
      this._history.append(paragraph);
    };
    if (!state || ["unknown", "unavailable"].includes(state.state)) {
      message("Detection history is unavailable.");
      return;
    }
    if (!state.attributes.history_complete) {
      message("Partial history: the station's total may be higher.");
    }
    const rows = state.attributes.detections ?? [];
    if (!rows.length) {
      if (state.attributes.history_complete) message("No detections met your confidence filter.");
      return;
    }
    const scroll = document.createElement("div");
    scroll.className = "scroll";
    const table = document.createElement("table");
    const headings = table.createTHead().insertRow();
    for (const column of ["Heard", "Bird", "Confidence", "Audio"]) {
      const heading = document.createElement("th");
      heading.scope = "col";
      heading.textContent = column;
      headings.append(heading);
    }
    const formatTime = new Intl.DateTimeFormat(this._hass.locale?.language, {
      month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit",
      timeZone: this._hass.locale?.time_zone === "server" ? this._hass.config.time_zone : undefined,
    });
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      const time = formatTime.format(new Date(row.detected_at));
      tr.insertCell().textContent = time;
      tr.insertCell().textContent = row.name;
      tr.insertCell().textContent = `${row.confidence}%`;
      const audio = tr.insertCell();
      if (row.clip_ref) {
        const button = document.createElement("button");
        button.textContent = "Play";
        button.setAttribute("aria-label", `Play ${row.name} (${time})`);
        button.addEventListener("click", () => this._play(row, time));
        audio.append(button);
      } else {
        audio.textContent = "No clip";
      }
    }
    scroll.append(table);
    this._history.append(scroll);
  }
}

customElements.define("terra-detections-card", TerraDetectionsCard);
