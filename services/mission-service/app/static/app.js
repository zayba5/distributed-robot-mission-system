// Plain-JS dashboard. All API calls use relative URLs so the UI works
// through the existing Docker port mapping (same origin as the Mission Service).

"use strict";

var POLL_MS = 2000;
var LIST_LIMIT = 20;
var listTimer = null;
var selectedMissionId = null;

function $(id) {
  return document.getElementById(id);
}

function setBadge(el, text, cls) {
  el.textContent = text;
  el.className = "badge " + cls;
}

function statusClass(status) {
  switch (status) {
    case "QUEUED": return "badge-queued";
    case "ASSIGNED": return "badge-assigned";
    case "COMPLETED": return "badge-completed";
    default: return "badge-unknown";
  }
}

// --- Health indicator ---
function checkHealth() {
  var el = $("health-indicator");
  fetch("/health")
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
    .then(function (data) {
      if (data && data.status === "healthy") {
        setBadge(el, "HEALTHY", "badge-healthy");
      } else {
        setBadge(el, "DEGRADED", "badge-down");
      }
    })
    .catch(function () {
      setBadge(el, "DOWN", "badge-down");
    });
}

function coord(x, y) {
  return "(" + x + ", " + y + ")";
}

function robotText(id) {
  return id === null || id === undefined ? "unassigned" : id;
}

// --- Selected mission detail panel ---
function renderMission(m) {
  $("status-card").hidden = false;
  $("m-id").textContent = m.mission_id;
  setBadge($("m-status"), m.status || "—", statusClass(m.status));
  $("m-robot").textContent = robotText(m.assigned_robot_id);
  $("m-start").textContent = coord(m.start_x, m.start_y);
  $("m-dest").textContent = coord(m.destination_x, m.destination_y);
}

// Read one mission directly (used when the selected mission is not in the
// most recent list page).
function fetchSelectedMission(missionId) {
  fetch("/missions/" + missionId)
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
    .then(renderMission)
    .catch(function () {
      $("poll-note").textContent = "Could not read selected mission; retrying…";
    });
}

// --- Summary + table ---
function renderSummary(missions) {
  var counts = { QUEUED: 0, ASSIGNED: 0, COMPLETED: 0 };
  missions.forEach(function (m) {
    if (counts.hasOwnProperty(m.status)) {
      counts[m.status] += 1;
    }
  });
  $("count-total").textContent = missions.length;
  $("count-queued").textContent = counts.QUEUED;
  $("count-assigned").textContent = counts.ASSIGNED;
  $("count-completed").textContent = counts.COMPLETED;
}

function renderTable(missions) {
  var body = $("missions-body");
  body.innerHTML = "";

  if (missions.length === 0) {
    var emptyRow = document.createElement("tr");
    emptyRow.innerHTML = '<td colspan="6" class="empty">No missions yet.</td>';
    body.appendChild(emptyRow);
    return;
  }

  missions.forEach(function (m) {
    var tr = document.createElement("tr");
    if (m.mission_id === selectedMissionId) {
      tr.className = "selected";
    }

    var idTd = document.createElement("td");
    idTd.textContent = m.mission_id;

    var statusTd = document.createElement("td");
    var badge = document.createElement("span");
    setBadge(badge, m.status || "—", statusClass(m.status));
    statusTd.appendChild(badge);

    var robotTd = document.createElement("td");
    robotTd.textContent = robotText(m.assigned_robot_id);

    var startTd = document.createElement("td");
    startTd.textContent = coord(m.start_x, m.start_y);

    var destTd = document.createElement("td");
    destTd.textContent = coord(m.destination_x, m.destination_y);

    var prioTd = document.createElement("td");
    prioTd.textContent = m.priority;

    tr.appendChild(idTd);
    tr.appendChild(statusTd);
    tr.appendChild(robotTd);
    tr.appendChild(startTd);
    tr.appendChild(destTd);
    tr.appendChild(prioTd);

    tr.addEventListener("click", function () {
      selectedMissionId = m.mission_id;
      renderMission(m);
      refreshList();
    });

    body.appendChild(tr);
  });
}

function updateSelectedFromList(missions) {
  if (selectedMissionId === null) {
    return;
  }
  var found = null;
  for (var i = 0; i < missions.length; i++) {
    if (missions[i].mission_id === selectedMissionId) {
      found = missions[i];
      break;
    }
  }
  if (found) {
    renderMission(found);
  } else {
    // Selected mission is older than the current list page; read it directly.
    fetchSelectedMission(selectedMissionId);
  }
}

function refreshList() {
  return fetch("/missions?limit=" + LIST_LIMIT)
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
    .then(function (data) {
      var missions = (data && data.missions) || [];
      renderSummary(missions);
      renderTable(missions);
      updateSelectedFromList(missions);
      $("list-error").hidden = true;
      $("refresh-note").textContent =
        "Last updated: " + new Date().toLocaleTimeString();
    })
    .catch(function (status) {
      var el = $("list-error");
      el.textContent = "Could not load missions (error " + status + "). Retrying…";
      el.hidden = false;
    });
}

function startListPolling() {
  if (listTimer) {
    clearInterval(listTimer);
  }
  refreshList();
  listTimer = setInterval(refreshList, POLL_MS);
}

// --- Form submission ---
function submitMission(evt) {
  evt.preventDefault();
  var errEl = $("form-error");
  errEl.hidden = true;
  var btn = $("submit-btn");
  btn.disabled = true;

  var payload = {
    start_x: parseInt($("start_x").value, 10),
    start_y: parseInt($("start_y").value, 10),
    destination_x: parseInt($("destination_x").value, 10),
    destination_y: parseInt($("destination_y").value, 10),
    priority: parseInt($("priority").value, 10)
  };

  fetch("/missions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  })
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
    .then(function (created) {
      selectedMissionId = created.mission_id;
      renderMission({
        mission_id: created.mission_id,
        status: created.status,
        assigned_robot_id: null,
        start_x: payload.start_x,
        start_y: payload.start_y,
        destination_x: payload.destination_x,
        destination_y: payload.destination_y
      });
      refreshList(); // refresh the full list immediately after submission
    })
    .catch(function (status) {
      errEl.textContent = "Failed to create mission (error " + status + ").";
      errEl.hidden = false;
    })
    .finally(function () {
      btn.disabled = false;
    });
}

document.addEventListener("DOMContentLoaded", function () {
  $("mission-form").addEventListener("submit", submitMission);
  checkHealth();
  setInterval(checkHealth, POLL_MS);
  startListPolling();
});
