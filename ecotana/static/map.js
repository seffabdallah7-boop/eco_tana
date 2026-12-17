(function () {
  "use strict";

  var COLORS = {
    ok: "#2e7d32",
    moyen: "#ef6c00",
    critique: "#c62828"
  };

  var DEFAULT_CENTER = [-18.9036, 47.5254];
  var DEFAULT_ZOOM = 12;

  function switchToFallback(wrap, message) {
    if (!wrap || wrap.classList.contains("offline")) {
      return;
    }
    wrap.classList.add("offline");
    var note = wrap.querySelector(".map-offline-note");
    if (note) {
      if (message) {
        note.textContent = message;
      }
      note.hidden = false;
    }
  }

  function tooltipElement(text) {
    var el = document.createElement("span");
    el.textContent = text;
    return el;
  }

  function popupContent(titleText, lines, linkHref, linkText) {
    var box = document.createElement("div");
    box.className = "map-popup";
    var title = document.createElement("strong");
    title.textContent = titleText;
    box.appendChild(title);
    lines.forEach(function (line) {
      var span = document.createElement("span");
      span.textContent = line;
      box.appendChild(span);
    });
    if (linkHref) {
      var link = document.createElement("a");
      link.href = linkHref;
      link.textContent = linkText;
      box.appendChild(link);
    }
    return box;
  }

  function fullscreenElement() {
    return document.fullscreenElement || document.webkitFullscreenElement || null;
  }

  function toggleFullscreen(wrap) {
    if (fullscreenElement() === wrap) {
      if (document.exitFullscreen) {
        var exitResult = document.exitFullscreen();
        if (exitResult && typeof exitResult.catch === "function") {
          exitResult.catch(function () {});
        }
      } else if (document.webkitExitFullscreen) {
        document.webkitExitFullscreen();
      }
      return;
    }
    var request = wrap.requestFullscreen || wrap.webkitRequestFullscreen;
    if (!request) {
      return;
    }
    var result = request.call(wrap);
    if (result && typeof result.catch === "function") {
      result.catch(function () {});
    }
  }

  function addFullscreenControl(map, wrap) {
    if (!wrap.requestFullscreen && !wrap.webkitRequestFullscreen) {
      return;
    }
    var control = L.control({ position: "topright" });
    control.onAdd = function () {
      var container = L.DomUtil.create("div", "map-fullscreen-control");
      var button = L.DomUtil.create("button", "map-fullscreen-btn", container);
      button.type = "button";
      button.title = "Plein écran";
      button.setAttribute("aria-label", "Afficher la carte en plein écran");
      button.setAttribute("aria-pressed", "false");

      function sync() {
        var active = fullscreenElement() === wrap;
        button.classList.toggle("is-fullscreen", active);
        button.title = active ? "Quitter le plein écran" : "Plein écran";
        button.setAttribute(
          "aria-label",
          active ? "Quitter le plein écran" : "Afficher la carte en plein écran"
        );
        button.setAttribute("aria-pressed", active ? "true" : "false");
        window.setTimeout(function () {
          map.invalidateSize();
        }, 80);
      }

      L.DomEvent.disableClickPropagation(container);
      L.DomEvent.disableScrollPropagation(container);
      L.DomEvent.on(button, "click", function (event) {
        L.DomEvent.stop(event);
        toggleFullscreen(wrap);
      });
      document.addEventListener("fullscreenchange", sync);
      document.addEventListener("webkitfullscreenchange", sync);
      return container;
    };
    control.addTo(map);
  }

  function parseList(value) {
    try {
      var parsed = JSON.parse(value || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
      return [];
    }
  }

  function validCoords(item) {
    return (
      item &&
      typeof item.latitude === "number" &&
      typeof item.longitude === "number" &&
      isFinite(item.latitude) &&
      isFinite(item.longitude)
    );
  }

  function initMap(container) {
    var wrap = container.closest("[data-ecotana-map]");
    if (!wrap) {
      return;
    }
    if (!window.L) {
      switchToFallback(wrap, "Bibliothèque de cartographie indisponible — affichage schématique de secours.");
      return;
    }

    var points = parseList(container.dataset.mapPoints);
    var robots = parseList(container.dataset.mapRobots);
    var bacBase = container.dataset.bacBase || "/bacs/";

    var map = L.map(container, {
      scrollWheelZoom: false,
      zoomControl: true,
      attributionControl: true
    });

    var tileLoaded = 0;
    var tileFailed = 0;
    var tiles = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    });
    tiles.on("tileload", function () {
      tileLoaded += 1;
    });
    tiles.on("tileerror", function () {
      tileFailed += 1;
      if (tileLoaded === 0 && tileFailed >= 4) {
        switchToFallback(wrap, "Fond de carte OpenStreetMap indisponible — affichage schématique de secours.");
      }
    });
    tiles.addTo(map);

    var bounds = L.latLngBounds([]);

    points.forEach(function (point) {
      if (!validCoords(point)) {
        return;
      }
      var latlng = [point.latitude, point.longitude];
      bounds.extend(latlng);
      var marker = L.circleMarker(latlng, {
        radius: 7,
        color: "#ffffff",
        weight: 1.5,
        opacity: 1,
        fillColor: COLORS[point.classe] || COLORS.ok,
        fillOpacity: 0.92
      });
      marker.bindTooltip(tooltipElement(point.code + " · " + point.niveau + " %"), {
        direction: "top",
        offset: [0, -6]
      });
      marker.bindPopup(
        popupContent(
          point.code + " — " + point.nom,
          [point.niveau + " % · " + point.classe],
          bacBase + point.id,
          "Voir la fiche du bac"
        )
      );
      marker.addTo(map);
    });

    var robotIcon = L.divIcon({
      className: "robot-marker",
      html: "",
      iconSize: [16, 16],
      iconAnchor: [8, 8],
      popupAnchor: [0, -10]
    });

    robots.forEach(function (robot) {
      if (!validCoords(robot)) {
        return;
      }
      var latlng = [robot.latitude, robot.longitude];
      bounds.extend(latlng);
      var marker = L.marker(latlng, { icon: robotIcon, title: robot.robot });
      marker.bindTooltip(tooltipElement(robot.robot + " · batterie " + robot.batterie + " %"), {
        direction: "top",
        offset: [0, -10]
      });
      marker.bindPopup(
        popupContent(robot.robot, [
          "Batterie " + robot.batterie + " %",
          "Statut : " + robot.statut
        ])
      );
      marker.addTo(map);
    });

    addFullscreenControl(map, wrap);

    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.12), { maxZoom: 16 });
    } else {
      map.setView(DEFAULT_CENTER, DEFAULT_ZOOM);
    }
  }

  function initAll() {
    var containers = document.querySelectorAll("[data-ecotana-map] .leaflet-map");
    Array.prototype.forEach.call(containers, initMap);
  }

  window.EcoTanaMap = {
    addFullscreenControl: addFullscreenControl
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAll);
  } else {
    initAll();
  }
})();
