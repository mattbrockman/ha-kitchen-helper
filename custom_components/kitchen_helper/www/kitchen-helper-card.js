/* Kitchen helper cards.
 * custom:kitchen-helper-card  the full recipe page
 * custom:kitchen-helper-strip a slim card for the home page: stop, open recipe, reminders
 * All text is set with textContent, because recipes come from the web.
 */
const h = (tag, cls, text, onTap) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  if (onTap) {
    node.addEventListener("click", onTap);
    if (tag !== "button") node.setAttribute("role", "button");
  }
  return node;
};

const STYLE = `
  :host { display: block; color: var(--primary-text-color); font-family: var(--ha-font-family-body, Roboto, sans-serif); }
  :host([hidden]) { display: none; }
  * { box-sizing: border-box; }
  button { font: inherit; font-weight: 600; font-size: 22px; min-height: 64px; padding: 0 26px; border: 0;
    border-radius: 16px; background: var(--secondary-background-color); color: var(--primary-text-color); touch-action: manipulation; }
  button:active { opacity: .6; }
  button.go { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.stop { background: #c62828; color: #fff; }
  .page { display: flex; flex-direction: column; height: calc(100vh - var(--kh-top, 72px)); height: calc(100dvh - var(--kh-top, 72px)); padding: 12px 20px; gap: 14px; }
  header, footer { display: flex; gap: 12px; align-items: center; flex: none; }
  header h1 { flex: 1; min-width: 0; margin: 0; font-size: 34px; line-height: 1.15; }
  header small { display: block; font-size: 19px; font-weight: 400; color: var(--secondary-text-color); margin-top: 2px; }
  footer button { flex: 1; min-height: 88px; font-size: 28px; }
  footer button.go { flex: 2; }
  main { flex: 1; min-height: 0; overflow-y: auto; display: grid; grid-template-columns: 1fr; gap: 8px 32px; align-content: start; }
  h2 { font-size: 20px; margin: 10px 12px 4px; color: var(--secondary-text-color); font-weight: 600; }
  .row { display: flex; gap: 16px; align-items: baseline; padding: 13px 12px; font-size: 30px; border-top: 1px solid var(--divider-color); line-height: 1.3; }
  .row .what { flex: 1; min-width: 0; }
  .row .cups { text-align: right; font-weight: 600; }
  h2 + .row { border-color: transparent; }
  .row .grams { width: 104px; text-align: right; color: var(--secondary-text-color); white-space: nowrap; }
  .row .number { width: 34px; font-weight: 700; color: var(--secondary-text-color); }
  .row.now { border-radius: 12px; border-color: transparent; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .row.now * { color: inherit; }
  .timers { display: flex; flex-wrap: wrap; gap: 12px; flex: none; }
  .timers:empty { display: none; }
  .timers div { font-size: 24px; font-weight: 600; padding: 10px 18px; border-radius: 14px; background: var(--secondary-background-color); font-variant-numeric: tabular-nums; }
  .wide { grid-column: 1 / -1; }
  .pick { display: flex; flex-wrap: wrap; gap: 12px; padding: 4px 12px; }
  .quiet { font-size: 24px; color: var(--secondary-text-color); padding: 12px; }
  .strip { display: flex; flex-direction: column; gap: 10px; }
  .strip .line { display: flex; align-items: center; gap: 12px; font-size: 22px; padding: 6px 6px 6px 16px; border-radius: 16px; background: var(--card-background-color); }
  .strip .line span { flex: 1; min-width: 0; }
  .strip button { min-height: 56px; }
  .strip .stop { min-height: 80px; font-size: 28px; }
  @media (orientation: landscape) and (min-width: 1000px) {
    .page.recipe main { grid-template-columns: 1fr 1fr; overflow: hidden; align-content: stretch; }
    .page.recipe section { overflow-y: auto; min-height: 0; }
  }
`;

class KitchenBase extends HTMLElement {
  setConfig(config) {
    this.config = { entity: "sensor.kitchen_now", ...config };
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.append(h("style", "", STYLE), h("div"));
    }
    this._key = undefined;
  }

  set hass(hass) {
    this._hass = hass;
    const now = hass.states[this.config.entity];
    const voice = this.config.voice && hass.states[this.config.voice];
    const speaking = voice ? voice.state === "responding" : false;
    // Every house event calls this. Redraw only when something here changed.
    const key = `${now ? now.last_updated : ""}|${now ? now.state : ""}|${speaking}`;
    if (key === this._key) return;
    this._key = key;
    const root = this.shadowRoot.lastElementChild;
    const scroll = [...root.querySelectorAll("main, section")].map((node) => node.scrollTop);
    root.replaceChildren(...this.draw(now ? now.attributes : {}, speaking));
    root.querySelectorAll("main, section").forEach((node, i) => (node.scrollTop = scroll[i] || 0));
    this.drawn();
  }

  drawn() {}
  send(command, data = {}) {
    this._hass.callService("kitchen_helper", "command", { command, ...data });
  }
  go(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }
}

class KitchenHelperCard extends KitchenBase {
  connectedCallback() {
    this._tick = setInterval(() => this.timers(), 1000);
  }
  disconnectedCallback() {
    clearInterval(this._tick);
  }

  timers() {
    const box = this.shadowRoot && this.shadowRoot.querySelector(".timers");
    if (!box || !this._hass) return;
    const states = this._hass.states;
    const now = states[this.config.entity];
    const texts = ((now && now.attributes.timers) || []).flatMap((id) => {
      const timer = states[id];
      if (!timer || !["active", "paused"].includes(timer.state)) return [];
      const [hrs, mins, secs] = (timer.attributes.remaining || "0:0:0").split(":").map(Number);
      const left =
        timer.state === "active"
          ? Math.max(0, Math.round((new Date(timer.attributes.finishes_at) - Date.now()) / 1000))
          : hrs * 3600 + mins * 60 + Math.round(secs);
      const two = (n) => String(n).padStart(2, "0");
      const clock = left >= 3600 ? `${Math.floor(left / 3600)}:${two(Math.floor(left / 60) % 60)}` : Math.floor(left / 60);
      const named = states[`input_text.${id.split(".")[1]}_name`];
      const name = named && !["", "timer", "unknown", "unavailable"].includes(named.state) ? named.state : "Timer";
      return [`${name[0].toUpperCase()}${name.slice(1)} ${clock}:${two(left % 60)}${timer.state === "paused" ? " paused" : ""}`];
    });
    if (box.textContent !== texts.join("")) box.replaceChildren(...texts.map((text) => h("div", "", text)));
  }

  draw(now, speaking) {
    const { recipe, place, note } = now;
    const page = h("div", `page ${recipe && !note ? "recipe" : ""}`);
    const head = h("header");
    const title = h("h1", "", note ? note.title || "On the screen" : recipe ? recipe.title : "Recipes");
    if (recipe && !note) {
      const about = [recipe.servings, recipe.source].filter(Boolean).join(" · ");
      if (about) title.append(h("small", "", about));
    }
    head.append(title);
    if (speaking || recipe) head.append(h("button", "stop", "Stop", () => this.send("stop")));
    if (recipe && !note && !now.saved) head.append(h("button", "", "Save", () => this.send("save")));
    head.append(
      recipe || note
        ? h("button", "", "Close", () => this.send("close"))
        : h("button", "", "Home", () => this.go(this.config.home || "/"))
    );
    const main = h("main");
    page.append(head, h("div", "timers"), main);
    if (note) {
      note.lines.forEach((line) => {
        const row = h("div", "row wide");
        row.append(h("div", "what", line));
        main.append(row);
      });
    } else if (recipe) {
      main.append(this.ingredients(recipe, place), this.steps(recipe, place));
      const foot = h("footer");
      foot.append(
        h("button", "", "Back", () => this.send("back")),
        h("button", "", "Read it", () => this.send("read")),
        h("button", "go", place ? "Next" : "Start", () => this.send("next"))
      );
      page.append(foot);
    } else {
      this.shelf(main, "Saved", now.saved_recipes || []);
      this.shelf(main, "Recent", now.recent_recipes || []);
      if (!main.children.length)
        main.append(h("div", "quiet wide", "Ask Alfred for a recipe and it will show up here."));
    }
    return [page];
  }

  row(part, index, place, cells) {
    const current = place && place[0] === part && place[1] === index;
    const row = h("div", `row${current ? " now" : ""}`, null, () =>
      this.send("go_to", { part, number: index + 1 })
    );
    row.append(...cells);
    return row;
  }

  ingredients(recipe, place) {
    const box = h("section");
    let group = null;
    recipe.ingredients.forEach((item, i) => {
      if (item.group !== group) {
        group = item.group;
        box.append(h("h2", "", group ? group[0].toUpperCase() + group.slice(1) : "Ingredients"));
      }
      box.append(
        this.row("ingredients", i, place, [
          h("div", "what", item.item),
          h("div", "cups", item.amount),
          h("div", "grams", item.grams ? `${item.grams} g` : ""),
        ])
      );
    });
    return box;
  }

  steps(recipe, place) {
    const box = h("section");
    if (recipe.steps.length) box.append(h("h2", "", "Steps"));
    recipe.steps.forEach((step, i) =>
      box.append(this.row("steps", i, place, [h("div", "number", i + 1), h("div", "what", step)]))
    );
    return box;
  }

  shelf(main, title, names) {
    if (!names.length) return;
    const pick = h("div", "pick wide");
    names.forEach((name) => pick.append(h("button", "", name, () => this.send("open_saved", { name }))));
    main.append(h("h2", "wide", title), pick);
  }

  drawn() {
    this.timers();
    // Fill the screen below whatever is above the card. A kiosk hides Home Assistant's top bar.
    requestAnimationFrame(() =>
      this.style.setProperty("--kh-top", `${Math.max(0, this.getBoundingClientRect().top)}px`)
    );
    const row = this.shadowRoot.querySelector(".row.now");
    if (row) requestAnimationFrame(() => row.scrollIntoView({ block: "center", behavior: "smooth" }));
  }
  getCardSize() {
    return 20;
  }
  getGridOptions() {
    return { columns: "full" };
  }
}

class KitchenHelperStrip extends KitchenBase {
  // Lets the dashboard keep updating the card while it hides itself.
  connectedWhileHidden = true;

  draw(now, speaking) {
    const box = h("div", "strip");
    if (speaking) box.append(h("button", "stop", "Stop talking", () => this.send("stop")));
    if (now.recipe) {
      const line = h("div", "line");
      line.append(
        h("span", "", now.recipe.title),
        h("button", "go", "Open recipe", () => this.go(this.config.recipe_page))
      );
      box.append(line);
    }
    (now.reminders || []).forEach((item) => {
      const due = new Date(item.due);
      const today = due.toDateString() === new Date().toDateString();
      const when = due.toLocaleString("en-US", {
        ...(today ? {} : { weekday: "short" }),
        hour: "numeric",
        minute: "2-digit",
      });
      const line = h("div", "line");
      line.append(
        h("span", "", `${when}: ${item.text}`),
        h("button", "", "Cancel", () => this.send("cancel_reminder", { number: item.id }))
      );
      box.append(line);
    });
    const empty = !box.children.length;
    if (this.hidden !== empty) {
      this.hidden = empty;
      this.dispatchEvent(
        new CustomEvent("card-visibility-changed", { detail: { value: !empty }, bubbles: true, composed: true })
      );
    }
    return [box];
  }
  getCardSize() {
    return 2;
  }
  getGridOptions() {
    return { columns: 12 };
  }
}

if (!customElements.get("kitchen-helper-card")) {
  customElements.define("kitchen-helper-card", KitchenHelperCard);
  customElements.define("kitchen-helper-strip", KitchenHelperStrip);
}
