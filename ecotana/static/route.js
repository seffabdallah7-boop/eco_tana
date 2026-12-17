(function () {
  "use strict";

  var mapEl = document.getElementById("route-map");
  if (!mapEl) {
    return;
  }

  var wrap = mapEl.closest(".map-wrap");
  var note = document.getElementById("route-map-note");
  var playBtn = document.getElementById("route-play");
  var resetBtn = document.getElementById("route-reset");
  var modeLabel = document.getElementById("route-mode-label");
  var progressFill = document.getElementById("route-progress-fill");
  var progressPct = document.getElementById("route-progress-pct");
  var distanceEl = document.getElementById("route-distance");
  var durationEl = document.getElementById("route-duration");
  var remainingEl = document.getElementById("route-remaining");
  var liveBadge = document.getElementById("route-live");
  var liveText = document.getElementById("route-live-text");
  var timelineEl = document.getElementById("route-timeline");
  var sourceUrl = mapEl.dataset.sourceUrl;

  var DEFAULT_CENTER = [-18.9036, 47.5254];
  var DEFAULT_ZOOM = 12;
  var TRUCK_SVG =
    '<svg viewBox="0 0 24 24" width="21" height="21" aria-hidden="true" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M1 5h13v11H1z"/><path d="M14 9h4l3 4v3h-7z"/>' +
    '<circle cx="6" cy="18" r="2"/><circle cx="17.5" cy="18" r="2"/></svg>';

  var map = null;
  var baseData = null;
  var geometry = [];
  var cum = [];
  var total = 0;
  var stopFractions = [];
  var stopMarkers = [];
  var truckMarker = null;
  var lastKnownLatLng = null;
  var currentLatLng = null;
  var lastTs = null;
  var liveSeen = false;

  var simActive = false;
  var simPaused = false;
  var simRaf = 0;
  var simStart = 0;
  var simElapsed = 0;
  var simDuration = 0;
  var tweenRaf = 0;

  function showNote(message) {
    if (!note) {
      return;
    }
    note.textContent = message;
    note.hidden = false;
  }

  function distMeters(first, second) {
    var lat1 = (first[0] * Math.PI) / 180;
    var lat2 = (second[0] * Math.PI) / 180;
    var dLat = lat2 - lat1;
    var dLon = ((second[1] - first[1]) * Math.PI) / 180;
    var h =
      Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
    return 2 * 6371000 * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function formatKm(km) {
    if (km >= 100) {
      return Math.round(km) + " km";
    }
    return (Math.round(km * 10) / 10).toFixed(1) + " km";
  }

  function formatDuration(minutes) {
    var totalMin = Math.max(1, Math.round(minutes));
    if (totalMin < 60) {
      return totalMin + " min";
    }
    var hours = Math.floor(totalMin / 60);
    var rest = totalMin % 60;
    return hours + " h" + (rest ? " " + rest + " min" : "");
  }

  function setBadge(state, text) {
    if (!liveBadge || !liveText) {
      return;
    }
    liveBadge.classList.toggle("is-live", state === "live");
    liveBadge.classList.toggle("is-sim", state === "sim");
    liveBadge.classList.toggle("is-paused", state === "paused");
    liveText.textContent = text;
  }

  function tooltipNode(text) {
    var el = document.createElement("span");
    el.textContent = text;
    return el;
  }

  function simplePopup(titleText, lines) {
    var box = document.createElement("div");
    box.className = "map-popup";
    var title = document.createElement("strong");
    title.textContent = titleText;
    box.appendChild(title);
    (lines || []).forEach(function (line) {
      var span = document.createElement("span");
      span.textContent = line;
      box.appendChild(span);
    });
    return box;
  }

  function stopPopup(arret, isLast) {
    var box = simplePopup(arret.code + " — " + arret.nom, [
      (isLast ? "Arrivée B" : "Arrêt " + arret.ordre) + " · " + arret.quartier,
      "Niveau " + arret.niveau_pct + " %"
    ]);
    var link = document.createElement("a");
    link.href = "/bacs/" + arret.bac_id;
    link.textContent = "Voir la fiche du bac";
    box.appendChild(link);
    return box;
  }

  function initMap() {
    if (!window.L) {
      showNote("Bibliothèque de cartographie indisponible — l'itinéraire ne peut pas être affiché.");
      return;
    }
    map = L.map(mapEl, {
      scrollWheelZoom: false,
      zoomControl: true,
      attributionControl: true
    });
    var tileLoaded = 0;
    var tileFailed = 0;
    var tiles = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    });
    tiles.on("tileload", function () {
      tileLoaded += 1;
    });
    tiles.on("tileerror", function () {
      tileFailed += 1;
      if (tileLoaded === 0 && tileFailed >= 4) {
        showNote("Fond de carte OpenStreetMap indisponible — l'itinéraire reste tracé.");
      }
    });
    tiles.addTo(map);
    if (window.EcoTanaMap && window.EcoTanaMap.addFullscreenControl && wrap) {
      window.EcoTanaMap.addFullscreenControl(map, wrap);
    }
    map.setView(DEFAULT_CENTER, DEFAULT_ZOOM);

    truckMarker = L.marker(DEFAULT_CENTER, {
      icon: L.divIcon({
        className: "route-truck",
        html:
          '<span class="route-truck-body">' +
          TRUCK_SVG +
          '</span><span class="route-truck-stem"></span>',
        iconSize: [40, 52],
        iconAnchor: [20, 50]
      }),
      interactive: false,
      keyboard: false,
      zIndexOffset: 1000
    });
  }

  function pinIcon(letter, kind) {
    return L.divIcon({
      className: "route-pin route-pin-" + kind,
      html: "<span>" + letter + "</span>",
      iconSize: [30, 30],
      iconAnchor: [15, 15],
      popupAnchor: [0, -16]
    });
  }

  function stopIcon(number, classe) {
    return L.divIcon({
      className: "route-stop " + (classe || "ok"),
      html: "<span>" + number + "</span>",
      iconSize: [26, 26],
      iconAnchor: [13, 13],
      popupAnchor: [0, -14]
    });
  }

  function fractionForLatLng(latlng) {
    if (!geometry.length || total <= 0) {
      return 0;
    }
    var bestIndex = 0;
    var bestDistance = Infinity;
    var cosLat = Math.cos((latlng[0] * Math.PI) / 180);
    for (var i = 0; i < geometry.length; i += 1) {
      var dLat = geometry[i][0] - latlng[0];
      var dLon = (geometry[i][1] - latlng[1]) * cosLat;
      var distance = dLat * dLat + dLon * dLon;
      if (distance < bestDistance) {
        bestDistance = distance;
        bestIndex = i;
      }
    }
    return cum[bestIndex] / total;
  }

  function positionAt(meters) {
    if (!geometry.length) {
      return null;
    }
    if (total <= 0 || meters <= 0) {
      return geometry[0];
    }
    if (meters >= total) {
      return geometry[geometry.length - 1];
    }
    var low = 0;
    var high = cum.length - 1;
    while (high - low > 1) {
      var mid = Math.floor((low + high) / 2);
      if (cum[mid] <= meters) {
        low = mid;
      } else {
        high = mid;
      }
    }
    var span = cum[high] - cum[low] || 1;
    var ratio = (meters - cum[low]) / span;
    return [
      geometry[low][0] + (geometry[high][0] - geometry[low][0]) * ratio,
      geometry[low][1] + (geometry[high][1] - geometry[low][1]) * ratio
    ];
  }

  function placeTruck(latlng) {
    currentLatLng = latlng;
    if (truckMarker && map) {
      truckMarker.setLatLng(latlng);
      if (!map.hasLayer(truckMarker)) {
        truckMarker.addTo(map);
      }
    }
  }

  function drawRoute(data) {
    var depart = data.depart;
    var arrets = data.arrets || [];
    var rawGeometry = (data.itineraire && data.itineraire.geometry) || [];

    geometry = [];
    rawGeometry.forEach(function (point) {
      if (Array.isArray(point) && point.length >= 2) {
        var lat = Number(point[0]);
        var lon = Number(point[1]);
        if (isFinite(lat) && isFinite(lon)) {
          geometry.push([lat, lon]);
        }
      }
    });
    if (geometry.length < 2) {
      geometry = [[depart.latitude, depart.longitude]];
      if (arrets.length) {
        var lastArret = arrets[arrets.length - 1];
        geometry.push([lastArret.latitude, lastArret.longitude]);
      }
    }

    cum = [0];
    for (var i = 1; i < geometry.length; i += 1) {
      cum.push(cum[i - 1] + distMeters(geometry[i - 1], geometry[i]));
    }
    total = cum[cum.length - 1] || 0;

    var bounds = L.latLngBounds([]);
    geometry.forEach(function (point) {
      bounds.extend(point);
    });

    L.polyline(geometry, {
      color: "#ffffff",
      weight: 9,
      opacity: 0.95,
      lineJoin: "round",
      lineCap: "round"
    }).addTo(map);
    L.polyline(geometry, {
      color: "#1565c0",
      weight: 5,
      opacity: 0.92,
      lineJoin: "round",
      lineCap: "round",
      dashArray: data.itineraire && data.itineraire.source === "ligne_directe" ? "10 9" : null
    }).addTo(map);

    var departLatLng = [depart.latitude, depart.longitude];
    var departMarker = L.marker(departLatLng, {
      icon: pinIcon("A", "a"),
      title: "Départ — " + depart.nom,
      zIndexOffset: 600
    }).addTo(map);
    departMarker.bindTooltip(tooltipNode("A · Départ — " + depart.nom), {
      direction: "top",
      offset: [0, -16]
    });
    departMarker.bindPopup(simplePopup("Départ — " + depart.nom, ["Point de départ du camion"]));

    var fractions = [0];
    stopMarkers = [];
    arrets.forEach(function (arret, index) {
      var latlng = [arret.latitude, arret.longitude];
      bounds.extend(latlng);
      var isLast = index === arrets.length - 1;
      var marker;
      if (isLast) {
        marker = L.marker(latlng, {
          icon: pinIcon("B", "b"),
          title: "Arrivée — " + arret.code,
          zIndexOffset: 650
        }).addTo(map);
        marker.bindTooltip(
          tooltipNode("B · Arrivée " + arret.code + " · " + arret.niveau_pct + " %"),
          { direction: "top", offset: [0, -16] }
        );
      } else {
        marker = L.marker(latlng, {
          icon: stopIcon(index + 1, arret.classe),
          title: arret.code,
          zIndexOffset: 400
        }).addTo(map);
        marker.bindTooltip(
          tooltipNode(index + 1 + ". " + arret.code + " · " + arret.niveau_pct + " %"),
          { direction: "top", offset: [0, -12] }
        );
      }
      marker.bindPopup(stopPopup(arret, isLast));
      stopMarkers.push({ marker: marker, dim: !isLast });
      fractions.push(fractionForLatLng(latlng));
    });

    if (!arrets.length) {
      var endLatLng = geometry[geometry.length - 1];
      bounds.extend(endLatLng);
      var endMarker = L.marker(endLatLng, {
        icon: pinIcon("B", "b"),
        title: "Arrivée",
        zIndexOffset: 650
      }).addTo(map);
      endMarker.bindTooltip(tooltipNode("B · Arrivée"), { direction: "top", offset: [0, -16] });
    }
    fractions.push(1);
    stopFractions = fractions;

    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.12), { maxZoom: 16 });
    }
  }

  function updateTimeline(fraction) {
    if (!timelineEl) {
      return;
    }
    var steps = timelineEl.querySelectorAll(".route-step");
    var nextFound = false;
    for (var i = 0; i < steps.length; i += 1) {
      var threshold = i < stopFractions.length ? stopFractions[i] : 1;
      var done = fraction >= threshold - 0.002;
      var isNext = false;
      if (!done && !nextFound) {
        isNext = true;
        nextFound = true;
      }
      steps[i].classList.toggle("is-done", done);
      steps[i].classList.toggle("is-next", isNext);
    }
    for (var j = 0; j < stopMarkers.length; j += 1) {
      var info = stopMarkers[j];
      if (info && info.dim && info.marker.getElement()) {
        var stopFraction = stopFractions[j + 1] !== undefined ? stopFractions[j + 1] : 1;
        info.marker.getElement().classList.toggle("is-done", fraction >= stopFraction - 0.002);
      }
    }
  }

  function setProgress(fraction) {
    var value = Math.max(0, Math.min(1, fraction || 0));
    var pct = Math.round(value * 100);
    if (progressFill) {
      progressFill.style.width = pct + "%";
    }
    if (progressPct) {
      progressPct.textContent = pct + " %";
    }
    if (remainingEl) {
      remainingEl.textContent = formatKm((total / 1000) * (1 - value));
    }
    updateTimeline(value);
  }

  function cancelTween() {
    if (tweenRaf) {
      window.cancelAnimationFrame(tweenRaf);
      tweenRaf = 0;
    }
  }

  function tweenTruck(target, duration) {
    cancelTween();
    var start = currentLatLng ? currentLatLng.slice() : target.slice();
    var startTime = null;
    function frame(now) {
      if (startTime === null) {
        startTime = now;
      }
      var ratio = duration > 0 ? Math.min(1, (now - startTime) / duration) : 1;
      var eased = ratio < 0.5 ? 2 * ratio * ratio : -1 + (4 - 2 * ratio) * ratio;
      placeTruck([
        start[0] + (target[0] - start[0]) * eased,
        start[1] + (target[1] - start[1]) * eased
      ]);
      if (ratio < 1) {
        tweenRaf = window.requestAnimationFrame(frame);
      } else {
        tweenRaf = 0;
        placeTruck(target);
      }
    }
    tweenRaf = window.requestAnimationFrame(frame);
  }

  function stopSimulation() {
    if (simRaf) {
      window.cancelAnimationFrame(simRaf);
      simRaf = 0;
    }
    simActive = false;
    simPaused = false;
  }

  function simTick(now) {
    if (!simActive || simPaused) {
      return;
    }
    simElapsed = now - simStart;
    var ratio = simDuration > 0 ? simElapsed / simDuration : 1;
    if (ratio >= 1) {
      placeTruck(total > 0 ? positionAt(total) : geometry[geometry.length - 1]);
      setProgress(1);
      stopSimulation();
      if (playBtn) {
        playBtn.textContent = "Relancer la simulation";
      }
      setBadge("done", "Terminé");
      return;
    }
    var traveled = total * ratio;
    placeTruck(total > 0 ? positionAt(traveled) : geometry[geometry.length - 1]);
    setProgress(total > 0 ? traveled / total : ratio);
    simRaf = window.requestAnimationFrame(simTick);
  }

  function startOrToggleSimulation() {
    if (!baseData || !truckMarker) {
      return;
    }
    cancelTween();
    if (simActive && !simPaused) {
      simPaused = true;
      if (simRaf) {
        window.cancelAnimationFrame(simRaf);
        simRaf = 0;
      }
      if (playBtn) {
        playBtn.textContent = "Reprendre";
      }
      setBadge("paused", "En pause");
      return;
    }
    if (simActive && simPaused) {
      simPaused = false;
      simStart = window.performance.now() - simElapsed;
      if (playBtn) {
        playBtn.textContent = "Mettre en pause";
      }
      setBadge("sim", "Simulation en cours");
      simRaf = window.requestAnimationFrame(simTick);
      return;
    }
    var km = total / 1000;
    simDuration = Math.max(14000, Math.min(32000, 7000 + km * 1600));
    simElapsed = 0;
    simActive = true;
    simPaused = false;
    simStart = window.performance.now();
    if (geometry.length) {
      placeTruck(positionAt(0));
    }
    setProgress(0);
    if (playBtn) {
      playBtn.textContent = "Mettre en pause";
    }
    setBadge("sim", "Simulation en cours");
    simRaf = window.requestAnimationFrame(simTick);
  }

  function resetView() {
    if (!baseData) {
      return;
    }
    cancelTween();
    stopSimulation();
    var target = lastKnownLatLng || geometry[0] || null;
    if (target) {
      placeTruck(target);
      setProgress(fractionForLatLng(target));
    }
    if (playBtn) {
      playBtn.textContent = "Lancer la simulation";
    }
    if (liveSeen) {
      setBadge("live", "En direct");
    } else if (baseData.robot) {
      setBadge("idle", "Position du robot");
    } else {
      setBadge("idle", "Prêt");
    }
  }

  function poll() {
    if (!sourceUrl) {
      return;
    }
    window
      .fetch(sourceUrl, { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("http");
        }
        return response.json();
      })
      .then(function (data) {
        var robot = data.robot;
        if (!robot || (lastTs !== null && robot.ts === lastTs)) {
          return;
        }
        lastTs = robot.ts;
        var lat = Number(robot.latitude);
        var lon = Number(robot.longitude);
        if (!isFinite(lat) || !isFinite(lon)) {
          return;
        }
        var target = [lat, lon];
        lastKnownLatLng = target;
        if (simActive) {
          stopSimulation();
          if (playBtn) {
            playBtn.textContent = "Lancer la simulation";
          }
        }
        liveSeen = true;
        setBadge("live", "En direct");
        tweenTruck(target, 1200);
        setProgress(fractionForLatLng(target));
      })
      .catch(function () {});
  }

  function loadData() {
    if (!sourceUrl) {
      if (modeLabel) {
        modeLabel.textContent = "Source de données indisponible.";
      }
      return;
    }
    window
      .fetch(sourceUrl, { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("http " + response.status);
        }
        return response.json();
      })
      .then(function (data) {
        baseData = data;
        var itineraire = data.itineraire || {};
        var arrets = data.arrets || [];
        if (distanceEl) {
          distanceEl.textContent = formatKm(Number(itineraire.distance_km || 0));
        }
        if (durationEl) {
          durationEl.textContent = formatDuration(Number(itineraire.duration_min || 0));
        }
        if (modeLabel) {
          var trace =
            itineraire.source === "osrm"
              ? "Tracé routier OpenStreetMap (OSRM)"
              : "Tracé direct à vol d'oiseau (OSRM indisponible)";
          modeLabel.textContent = trace + " · " + arrets.length + " arrêt" + (arrets.length > 1 ? "s" : "");
        }
        if (!map) {
          setBadge("idle", "Carte indisponible");
          return;
        }
        drawRoute(data);
        if (data.robot) {
          var robotLatLng = [Number(data.robot.latitude), Number(data.robot.longitude)];
          lastKnownLatLng = robotLatLng;
          lastTs = data.robot.ts;
          placeTruck(robotLatLng);
          setProgress(fractionForLatLng(robotLatLng));
          setBadge("idle", "Position du robot");
        } else {
          lastKnownLatLng = geometry[0];
          placeTruck(geometry[0]);
          setProgress(0);
          setBadge("idle", "Prêt");
        }
        if (playBtn) {
          playBtn.disabled = false;
        }
        window.setInterval(poll, 1500);
      })
      .catch(function () {
        if (modeLabel) {
          modeLabel.textContent = "Impossible de charger l'itinéraire.";
        }
        setBadge("error", "Hors ligne");
      });
  }

  if (playBtn) {
    playBtn.addEventListener("click", startOrToggleSimulation);
  }
  if (resetBtn) {
    resetBtn.addEventListener("click", resetView);
  }

  initMap();
  loadData();
})();
