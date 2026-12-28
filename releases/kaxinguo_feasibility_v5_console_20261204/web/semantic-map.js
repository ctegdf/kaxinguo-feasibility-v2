window.SemanticMap = (() => {
  const ROOM_POSITIONS = {
    bedroom_top_left: [13, 11],
    bedroom_top_center: [38, 11],
    study_top_right: [87, 11],
    balcony_left: [13, 30.5],
    kitchen_left_upper: [38, 30.5],
    dining_area_top_center: [63, 30.5],
    home_entry_right: [87, 30.5],
    bathroom_left_middle_upper: [13, 50],
    central_hall_center: [63, 50],
    bathroom_left_middle_lower: [13, 69.5],
    bedroom_bottom_left: [38, 69.5],
    living_room_bottom_center: [63, 69.5],
    balcony_bottom: [63, 89],
  };
  const WIDTH_TO_HEIGHT = 1.14;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function link(from, to) {
    const [x1, y1] = ROOM_POSITIONS[from];
    const [x2, y2] = ROOM_POSITIONS[to];
    const dx = x2 - x1;
    const dy = (y2 - y1) / WIDTH_TO_HEIGHT;
    const line = element("span", "map-link");
    line.style.left = `${x1}%`;
    line.style.top = `${y1}%`;
    line.style.width = `${Math.hypot(dx, dy)}%`;
    line.style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
    return line;
  }

  function mount(container, config, onStartLocationSelected) {
    const map = config.semantic_map;
    const rooms = new Map();
    const scene = element("div", "map-scene");
    const connections = element("div", "map-links");
    connections.setAttribute("aria-hidden", "true");
    scene.style.aspectRatio = WIDTH_TO_HEIGHT;
    scene.append(connections);

    for (const room of map.locations) {
      const position = ROOM_POSITIONS[room.id];
      if (!position) continue;
      for (const neighbor of room.connected_to) {
        if (room.id < neighbor && ROOM_POSITIONS[neighbor]) connections.append(link(room.id, neighbor));
      }
      const button = element("button", "map-room", room.label);
      button.type = "button";
      button.disabled = true;
      button.dataset.locationId = room.id;
      button.dataset.roomType = room.type;
      button.style.left = `${position[0]}%`;
      button.style.top = `${position[1]}%`;
      button.addEventListener("click", () => onStartLocationSelected(room.id));
      scene.append(button);
      rooms.set(room.id, {button, label: room.label});
    }

    const heading = element("div", "map-heading");
    const title = element("h2", "map-title", "当前语义地图");
    title.id = `${container.id}-title`;
    const version = element("span", "map-version", `v${map.version}`);
    heading.append(title, version);
    const footer = element("div", "map-footer");
    const position = element("p", "map-position");
    position.setAttribute("aria-live", "polite");
    const help = element("p", "map-hint", "语义拓扑示意 · 连线表示地点相邻");
    footer.append(position, help);
    const robot = element("span", "map-robot");
    robot.setAttribute("aria-hidden", "true");

    container.classList.add("semantic-map");
    container.setAttribute("aria-labelledby", title.id);
    container.replaceChildren(heading, scene, footer);

    return {
      update(locationId, {selectable = false, lastConfirmed = null} = {}) {
        const current = rooms.get(locationId);
        const last = current || selectable ? null : rooms.get(lastConfirmed);
        for (const room of rooms.values()) {
          const {button, label} = room;
          button.disabled = !selectable;
          delete button.dataset.mark;
          button.removeAttribute("aria-current");
          button.setAttribute("aria-label", label);
        }
        if (current) {
          current.button.dataset.mark = "current";
          current.button.setAttribute("aria-current", "location");
          position.textContent = `${selectable ? "起点" : "当前位置"} · ${current.label}`;
          current.button.append(robot);
        } else {
          position.textContent = last ? `位置未知 · 上次确认在${last.label}` : "位置未知";
          if (last) {
            last.button.dataset.mark = "last";
            last.button.setAttribute("aria-label", `${last.label}，上次确认位置`);
          }
          position.prepend(robot);
        }
      },
    };
  }

  return {mount};
})();
