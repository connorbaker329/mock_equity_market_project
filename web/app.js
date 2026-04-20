const SVG_NS = "http://www.w3.org/2000/svg";
const CLIENT_HISTORY_LIMIT = 960;
const DEFAULT_VIEW_TICKS = 120;
const MIN_VIEW_TICKS = 12;
const MIN_POLL_INTERVAL_MS = 40;
const MAX_POLL_INTERVAL_MS = 1000;

const form = document.getElementById("config-form");
const stateStore = {
  defaultConfig: null,
  config: null,
  state: null,
  syncInFlight: false,
  syncTimer: null,
  view: {
    autoFollow: true,
    startTick: null,
    spanTicks: DEFAULT_VIEW_TICKS,
    drag: null,
  },
  inspection: {
    scope: "asset",
    nodeId: null,
  },
  validation: {
    scenarioId: "single_asset_baseline",
    selectedAssetId: null,
    selectedNodeId: null,
    loadedScenarioId: null,
    lastRunScenarioId: null,
    lastRunTick: null,
  },
  startupHierarchy: null,
  analytics: {
    data: null,
    requestInFlight: false,
    requestKey: null,
    pendingRefresh: false,
  },
};

const EVENT_MODEL_DEFAULTS = {
  random_event_probability: 0.015,
  periodic_interval_mean: 80,
  periodic_interval_std: 12,
  periodic_expected_lead_mean: 18,
  periodic_expected_lead_std: 4,
  periodic_change_mean: 0,
  periodic_change_std: 6,
  random_change_mean: 0,
  random_change_std: 2.5,
  time_decay_coefficient: 0.12,
  time_decay_exponent: 1,
  squared_error_coefficient: 80,
  squared_error_exponent: 1,
  intercept: 0,
  no_effect_window_pct: 0.6,
  buy_probability_sensitivity: 0.42,
  offset_low_sensitivity: 0.35,
  offset_high_sensitivity: 0.8,
  offset_scale_sensitivity: 0.8,
  offset_shape_sensitivity: 0.55,
  offset_max_sensitivity: 0.95,
  propagation_strength: 1.0,
  return_feedback_strength: 18.0,
  flow_skew_damping: 0.55,
  return_feedback_damping: 0.6,
  stability_volatility_floor: 0.003,
  stability_zscore_strength: 0.3,
  bias_reversal_damping: 0.45,
  default_persistent_unwind_ticks: 12,
  component_multipliers: {
    transient: 1.0,
    expected: 0.82,
    surprise: 1.08,
    persistent: 0.95,
  },
};

const ADAPTIVE_EXECUTION_DEFAULTS = {
  reference_price_mode: "mid_or_last",
  min_offset: 0.0005,
  offset_decay_rate: 0.06,
  hysteresis_ticks: 2.0,
  hysteresis_spread_weight: 0.25,
  hysteresis_volatility_weight: 0.5,
  cooldown_ticks: 2,
  freeze_distance_ticks: 1.5,
  freeze_min_ticks: 0,
  toward_reprice_fraction: 0.72,
  away_reprice_fraction: 0.22,
  toward_stage_boost: 0.12,
  max_reprice_count: 12,
  escalation_age_thresholds: [6, 12, 20],
  marketable_stage: 2,
  aggressive_cross_ticks: 0.5,
  hard_cancel_age: 36,
  urgency_scale: 1.0,
  initial_offset_distribution: {
    kind: "weibull_float",
    params: { low: 0.0025, scale: 0.006, shape: 1.15, max: 0.03, buy_probability_skew: 0.5 },
  },
};

const VALIDATION_DEBUG_DEFAULTS = {
  propagation_strength: 1.0,
  asset_event_sensitivity: 1.0,
  return_feedback_strength: 18.0,
  flow_skew_damping: 0.55,
  return_feedback_damping: 0.6,
  stability_volatility_floor: 0.003,
  stability_zscore_strength: 0.3,
  bias_reversal_damping: 0.45,
  default_persistent_unwind_ticks: 12,
  hybrid_band_start_pct: 0.2,
  hybrid_band_growth_pct: 0.25,
  hybrid_pull_start: 1.25,
  hybrid_pull_decay: 0.35,
};

const MOCK_MARKET_BLUEPRINT = [
  {
    id: "tech",
    name: "Technology",
    industries: [
      {
        id: "software",
        name: "Software",
        assets: [
          { id: "alpha", name: "Atlas Software", symbol: "ATSW", initialValue: 100 },
          { id: "beta", name: "Beacon Software", symbol: "BCSW", initialValue: 102 },
          { id: "gamma", name: "Circuit Software", symbol: "CRSW", initialValue: 104 },
        ],
      },
      {
        id: "semiconductors",
        name: "Semiconductors",
        assets: [
          { id: "alpha", name: "Axis Semi", symbol: "AXSM", initialValue: 106 },
          { id: "beta", name: "Boron Chips", symbol: "BRCH", initialValue: 108 },
          { id: "gamma", name: "Core Foundry", symbol: "CRFD", initialValue: 110 },
        ],
      },
      {
        id: "cloud",
        name: "Cloud Infrastructure",
        assets: [
          { id: "alpha", name: "Aurora Cloud", symbol: "ARCL", initialValue: 112 },
          { id: "beta", name: "Bridge Compute", symbol: "BGCP", initialValue: 114 },
          { id: "gamma", name: "Cluster Fabric", symbol: "CLFB", initialValue: 116 },
        ],
      },
    ],
  },
  {
    id: "health",
    name: "Healthcare",
    industries: [
      {
        id: "biotech",
        name: "Biotech",
        assets: [
          { id: "alpha", name: "Axiom Bio", symbol: "AXBI", initialValue: 98 },
          { id: "beta", name: "Beacon Bio", symbol: "BCBI", initialValue: 100 },
          { id: "gamma", name: "Cinder Bio", symbol: "CNBI", initialValue: 102 },
        ],
      },
      {
        id: "devices",
        name: "Medical Devices",
        assets: [
          { id: "alpha", name: "Aster Devices", symbol: "ASDV", initialValue: 104 },
          { id: "beta", name: "Beryl Devices", symbol: "BEDV", initialValue: 106 },
          { id: "gamma", name: "Cobalt Devices", symbol: "CODV", initialValue: 108 },
        ],
      },
      {
        id: "services",
        name: "Healthcare Services",
        assets: [
          { id: "alpha", name: "Arbor Health", symbol: "ARHT", initialValue: 110 },
          { id: "beta", name: "Bright Health", symbol: "BGHT", initialValue: 112 },
          { id: "gamma", name: "Civic Health", symbol: "CVHT", initialValue: 114 },
        ],
      },
    ],
  },
  {
    id: "energy",
    name: "Energy",
    industries: [
      {
        id: "integrated",
        name: "Integrated Energy",
        assets: [
          { id: "alpha", name: "Apex Integrated", symbol: "APIN", initialValue: 92 },
          { id: "beta", name: "Beacon Integrated", symbol: "BEIN", initialValue: 94 },
          { id: "gamma", name: "Crown Integrated", symbol: "CRIN", initialValue: 96 },
        ],
      },
      {
        id: "renewables",
        name: "Renewables",
        assets: [
          { id: "alpha", name: "Aurora Renewables", symbol: "ARNW", initialValue: 98 },
          { id: "beta", name: "Basin Renewables", symbol: "BANW", initialValue: 100 },
          { id: "gamma", name: "Current Renewables", symbol: "CUNW", initialValue: 102 },
        ],
      },
      {
        id: "exploration",
        name: "Exploration",
        assets: [
          { id: "alpha", name: "Aegis Exploration", symbol: "AGEX", initialValue: 104 },
          { id: "beta", name: "Boulder Exploration", symbol: "BDEX", initialValue: 106 },
          { id: "gamma", name: "Canyon Exploration", symbol: "CYEX", initialValue: 108 },
        ],
      },
    ],
  },
];

const STARTUP_HIERARCHY_DEFAULTS = {
  sectorCount: Math.max(1, MOCK_MARKET_BLUEPRINT.length),
  industriesPerSector: Math.max(1, ...MOCK_MARKET_BLUEPRINT.map((sector) => sector.industries?.length || 0)),
  assetsPerIndustry: Math.max(
    1,
    ...MOCK_MARKET_BLUEPRINT.flatMap((sector) => (sector.industries || []).map((industry) => industry.assets?.length || 0)),
  ),
  performanceTrackingEnabled: false,
};
const SAVED_PRESET_STORAGE_KEY = "mock-equity-market.saved-preset.v1";
const SAVED_PRESET_VERSION = 1;

const fields = [
  "rng_seed",
  "n_ticks",
  "starting_price",
  "participant_slots",
  "min_tick",
  "price_floor",
  "action_probability",
  "buy_probability",
  "market_order_ratio",
  "adaptive_order_ratio",
  "cancellation_probability",
  "bootstrap_book_levels",
  "bootstrap_level_size",
  "bootstrap_price_step",
];

const DISTRIBUTION_EDITORS = {
  orderSize: {
    selectId: "order-size-kind",
    containerId: "order-size-params",
    previewId: "order-size-preview",
    summaryId: "order-size-preview-summary",
    domain: "int",
    defaultKind: "uniform",
    defaults: {
      uniform: { low: 1, high: 25 },
      power: { low: 1, high: 30, alpha: 1.3 },
      weibull: { low: 1, scale: 7, shape: 1.4, max: 60 },
    },
    fields: {
      uniform: [
        { key: "low", label: "Min", step: "1" },
        { key: "high", label: "Max", step: "1" },
      ],
      power: [
        { key: "low", label: "Min", step: "1" },
        { key: "high", label: "Max", step: "1" },
        { key: "alpha", label: "Exponent", step: "0.05" },
      ],
      weibull: [
        { key: "low", label: "Min", step: "1" },
        { key: "scale", label: "Scale", step: "0.5" },
        { key: "shape", label: "Shape", step: "0.05" },
        { key: "max", label: "Max", step: "1" },
      ],
    },
  },
  limitOffset: {
    selectId: "limit-offset-kind",
    containerId: "limit-offset-params",
    previewId: "limit-offset-preview",
    summaryId: "limit-offset-preview-summary",
    domain: "float",
    defaultKind: "weibull",
    defaults: {
      uniform: { low: 0.05, high: 1.0 },
      power: { low: 0.05, high: 1.2, alpha: 1.0, buy_probability_skew: 1.2 },
      weibull: { low: 0.05, scale: 0.55, shape: 1.2, max: 3.0, buy_probability_skew: 1.25 },
    },
    fields: {
      uniform: [
        { key: "low", label: "Min", step: "0.01" },
        { key: "high", label: "Max", step: "0.01" },
      ],
      power: [
        { key: "low", label: "Min", step: "0.01" },
        { key: "high", label: "Max", step: "0.01" },
        { key: "alpha", label: "Exponent", step: "0.05" },
        { key: "buy_probability_skew", label: "Buy-prob skew", step: "0.05" },
      ],
      weibull: [
        { key: "low", label: "Min", step: "0.01" },
        { key: "scale", label: "Scale", step: "0.01" },
        { key: "shape", label: "Shape", step: "0.05" },
        { key: "max", label: "Max", step: "0.01" },
        { key: "buy_probability_skew", label: "Buy-prob skew", step: "0.05" },
      ],
    },
  },
  adaptiveOffset: {
    selectId: "adaptive-offset-kind",
    containerId: "adaptive-offset-params",
    previewId: "adaptive-offset-preview",
    summaryId: "adaptive-offset-preview-summary",
    domain: "float",
    defaultKind: "weibull",
    defaults: {
      uniform: { low: 0.001, high: 0.02 },
      power: { low: 0.001, high: 0.02, alpha: 1.2, buy_probability_skew: 0.5 },
      weibull: { low: 0.0025, scale: 0.006, shape: 1.15, max: 0.03, buy_probability_skew: 0.5 },
    },
    fields: {
      uniform: [
        { key: "low", label: "Min", step: "0.0001" },
        { key: "high", label: "Max", step: "0.0001" },
      ],
      power: [
        { key: "low", label: "Min", step: "0.0001" },
        { key: "high", label: "Max", step: "0.0001" },
        { key: "alpha", label: "Exponent", step: "0.05" },
        { key: "buy_probability_skew", label: "Buy-prob skew", step: "0.05" },
      ],
      weibull: [
        { key: "low", label: "Min", step: "0.0001" },
        { key: "scale", label: "Scale", step: "0.0001" },
        { key: "shape", label: "Shape", step: "0.05" },
        { key: "max", label: "Max", step: "0.0001" },
        { key: "buy_probability_skew", label: "Buy-prob skew", step: "0.05" },
      ],
    },
  },
};

function svgElement(name, attrs = {}) {
  const element = document.createElementNS(SVG_NS, name);
  Object.entries(attrs).forEach(([key, value]) => {
    if (value !== undefined && value !== null) {
      element.setAttribute(key, String(value));
    }
  });
  return element;
}

function clearSvg(svg) {
  while (svg.firstChild) {
    svg.removeChild(svg.firstChild);
  }
}

function setField(name, value) {
  const element = form.elements.namedItem(name);
  if (element) {
    element.value = value;
  }
}

function setElementValue(id, value) {
  const element = document.getElementById(id);
  if (element) {
    element.value = value;
  }
}

function setCheckbox(id, checked) {
  const element = document.getElementById(id);
  if (element) {
    element.checked = Boolean(checked);
  }
}

function deepClone(value) {
  return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
}

function getNumber(name) {
  return Number(form.elements.namedItem(name).value);
}

function getElementValue(id) {
  return document.getElementById(id).value;
}

function getElementNumber(id) {
  return Number(document.getElementById(id).value);
}

function getCheckbox(id) {
  return Boolean(document.getElementById(id).checked);
}

function getTicksPerSecond() {
  return Number(document.getElementById("ticks-per-second").value);
}

function getDepthLevels() {
  return Math.max(1, Math.trunc(Number(document.getElementById("book-depth").value) || 12));
}

function overlayEnabled() {
  return document.getElementById("overlay-toggle").checked;
}

function normalizeHierarchyCount(value, fallback, maxValue) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return fallback;
  }
  return Math.max(1, Math.min(maxValue, Math.round(numeric)));
}

function normalizeStartupHierarchySelection(selection = {}, fallback = STARTUP_HIERARCHY_DEFAULTS) {
  return {
    sectorCount: normalizeHierarchyCount(selection?.sectorCount, fallback.sectorCount, 12),
    industriesPerSector: normalizeHierarchyCount(
      selection?.industriesPerSector,
      fallback.industriesPerSector,
      12,
    ),
    assetsPerIndustry: normalizeHierarchyCount(
      selection?.assetsPerIndustry,
      fallback.assetsPerIndustry,
      16,
    ),
    performanceTrackingEnabled: Boolean(selection?.performanceTrackingEnabled),
  };
}

function validationDebugValuesFromConfig(config = {}) {
  const firstAssetNode = Array.isArray(config?.hierarchy?.nodes)
    ? config.hierarchy.nodes.find((node) => node?.type === "asset")
    : null;
  const inferredAssetSensitivity = Number(
    firstAssetNode?.event_sensitivity?.transient_shock
      ?? firstAssetNode?.event_sensitivity?.scheduled_release
      ?? firstAssetNode?.event_sensitivity?.persistent_condition
      ?? firstAssetNode?.event_sensitivity?.validation_hybrid_news,
  );
  return {
    propagation_strength: config.event_model?.propagation_strength,
    asset_event_sensitivity: Number.isFinite(inferredAssetSensitivity)
      ? inferredAssetSensitivity
      : VALIDATION_DEBUG_DEFAULTS.asset_event_sensitivity,
    return_feedback_strength: config.event_model?.return_feedback_strength,
    flow_skew_damping: config.event_model?.flow_skew_damping,
    return_feedback_damping: config.event_model?.return_feedback_damping,
    stability_volatility_floor: config.event_model?.stability_volatility_floor,
    stability_zscore_strength: config.event_model?.stability_zscore_strength,
    bias_reversal_damping: config.event_model?.bias_reversal_damping,
    default_persistent_unwind_ticks: config.event_model?.default_persistent_unwind_ticks,
  };
}

function presetStorage() {
  try {
    return window.localStorage;
  } catch (error) {
    return null;
  }
}

function inferStartupHierarchySelection(config = {}) {
  const nodes = Array.isArray(config?.hierarchy?.nodes) ? config.hierarchy.nodes : [];
  if (!nodes.length) {
    return normalizeStartupHierarchySelection(
      { performanceTrackingEnabled: Boolean(config?.performance_tracking_enabled) },
      STARTUP_HIERARCHY_DEFAULTS,
    );
  }

  const industriesBySector = new Map();
  const assetsByIndustry = new Map();
  let sectorCount = 0;

  nodes.forEach((node) => {
    if (node?.type === "sector") {
      sectorCount += 1;
    }
    if (node?.type === "industry" && node.parent_id) {
      industriesBySector.set(node.parent_id, (industriesBySector.get(node.parent_id) || 0) + 1);
    }
    if (node?.type === "asset" && node.parent_id) {
      assetsByIndustry.set(node.parent_id, (assetsByIndustry.get(node.parent_id) || 0) + 1);
    }
  });

  return normalizeStartupHierarchySelection(
    {
      sectorCount: sectorCount || STARTUP_HIERARCHY_DEFAULTS.sectorCount,
      industriesPerSector: Math.max(
        STARTUP_HIERARCHY_DEFAULTS.industriesPerSector,
        ...Array.from(industriesBySector.values()),
      ),
      assetsPerIndustry: Math.max(
        STARTUP_HIERARCHY_DEFAULTS.assetsPerIndustry,
        ...Array.from(assetsByIndustry.values()),
      ),
      performanceTrackingEnabled: Boolean(config?.performance_tracking_enabled),
    },
    STARTUP_HIERARCHY_DEFAULTS,
  );
}

function normalizeSavedPreset(snapshot) {
  if (!snapshot || typeof snapshot !== "object" || !snapshot.config || typeof snapshot.config !== "object") {
    return null;
  }

  const config = deepClone(snapshot.config);
  const inferredStartupHierarchy = inferStartupHierarchySelection(config);
  return {
    version: Number(snapshot.version || SAVED_PRESET_VERSION),
    savedAt: typeof snapshot.savedAt === "string" ? snapshot.savedAt : null,
    config,
    startupHierarchy: normalizeStartupHierarchySelection(
      snapshot.startupHierarchy || inferredStartupHierarchy,
      inferredStartupHierarchy,
    ),
    validationDebug: snapshot.validationDebug && typeof snapshot.validationDebug === "object"
      ? deepClone(snapshot.validationDebug)
      : validationDebugValuesFromConfig(config),
  };
}

function readSavedPreset() {
  const storage = presetStorage();
  if (!storage) {
    return null;
  }

  const raw = storage.getItem(SAVED_PRESET_STORAGE_KEY);
  if (!raw) {
    return null;
  }

  try {
    const preset = normalizeSavedPreset(JSON.parse(raw));
    if (preset) {
      return preset;
    }
  } catch (error) {
    // Ignore malformed stored presets and fall back to fresh defaults.
  }

  storage.removeItem(SAVED_PRESET_STORAGE_KEY);
  return null;
}

function writeSavedPreset(snapshot) {
  const storage = presetStorage();
  if (!storage) {
    throw new Error("Browser storage is unavailable, so presets cannot be saved.");
  }
  storage.setItem(SAVED_PRESET_STORAGE_KEY, JSON.stringify({
    ...snapshot,
    version: SAVED_PRESET_VERSION,
  }));
}

function clearSavedPreset() {
  const storage = presetStorage();
  if (!storage) {
    return;
  }
  storage.removeItem(SAVED_PRESET_STORAGE_KEY);
}

function updateSavedPresetButtonState() {
  const button = document.getElementById("load-preset-btn");
  const savedPreset = readSavedPreset();
  const hasSavedPreset = Boolean(savedPreset);
  button.disabled = !hasSavedPreset;
  button.title = hasSavedPreset
    ? `Load saved preset${savedPreset.savedAt ? ` from ${new Date(savedPreset.savedAt).toLocaleString()}` : ""}`
    : "No saved preset is available.";
}

function mergeConfigWithDefaults(defaults = {}, config = {}) {
  const base = deepClone(defaults || {});
  const override = deepClone(config || {});
  return {
    ...base,
    ...override,
    cooldown_distribution: override.cooldown_distribution || base.cooldown_distribution,
    order_size_distribution: override.order_size_distribution || base.order_size_distribution,
    limit_offset_distribution: override.limit_offset_distribution || base.limit_offset_distribution,
    adaptive_execution: {
      ...(base.adaptive_execution || {}),
      ...(override.adaptive_execution || {}),
    },
    event_model: {
      ...(base.event_model || {}),
      ...(override.event_model || {}),
    },
    relationships: {
      ...(base.relationships || {}),
      ...(override.relationships || {}),
    },
    microstructure: {
      ...(base.microstructure || {}),
      ...(override.microstructure || {}),
    },
    hierarchy: override.hierarchy || base.hierarchy,
  };
}

function buildBootConfig(defaults, startupSelection, assetSensitivity = VALIDATION_DEBUG_DEFAULTS.asset_event_sensitivity) {
  const normalizedSelection = normalizeStartupHierarchySelection(startupSelection, STARTUP_HIERARCHY_DEFAULTS);
  const config = deepClone(defaults || {});
  config.performance_tracking_enabled = Boolean(normalizedSelection.performanceTrackingEnabled);
  config.hierarchy = buildStartupMarketHierarchy(normalizedSelection, assetSensitivity);
  return config;
}

function setStartupHierarchyModalOpen(isOpen) {
  const modal = document.getElementById("startup-hierarchy-modal");
  modal.hidden = !isOpen;
  document.body.classList.toggle("modal-open", isOpen);
}

function populateStartupHierarchyForm(selection = STARTUP_HIERARCHY_DEFAULTS) {
  const normalizedSelection = normalizeStartupHierarchySelection(selection, STARTUP_HIERARCHY_DEFAULTS);
  document.getElementById("startup-sector-count").value = normalizedSelection.sectorCount;
  document.getElementById("startup-industry-count").value = normalizedSelection.industriesPerSector;
  document.getElementById("startup-asset-count").value = normalizedSelection.assetsPerIndustry;
  document.getElementById("startup-performance-tracking").checked = Boolean(normalizedSelection.performanceTrackingEnabled);
  document.getElementById("startup-hierarchy-submit").disabled = false;
}

function readStartupHierarchyForm() {
  return normalizeStartupHierarchySelection({
    sectorCount: document.getElementById("startup-sector-count").value,
    industriesPerSector: document.getElementById("startup-industry-count").value,
    assetsPerIndustry: document.getElementById("startup-asset-count").value,
    performanceTrackingEnabled: getCheckbox("startup-performance-tracking"),
  });
}

function requestStartupHierarchySelection(initialSelection = STARTUP_HIERARCHY_DEFAULTS) {
  populateStartupHierarchyForm(initialSelection);
  setStartupHierarchyModalOpen(true);
  window.setTimeout(() => {
    document.getElementById("startup-sector-count").focus();
    document.getElementById("startup-sector-count").select();
  }, 0);

  return new Promise((resolve) => {
    const formElement = document.getElementById("startup-hierarchy-form");
    const submitButton = document.getElementById("startup-hierarchy-submit");
    const handleSubmit = (event) => {
      event.preventDefault();
      submitButton.disabled = true;
      const selection = readStartupHierarchyForm();
      stateStore.startupHierarchy = selection;
      setStartupHierarchyModalOpen(false);
      resolve(selection);
    };
    formElement.addEventListener("submit", handleSubmit, { once: true });
  });
}

function setSelectValue(id, value) {
  const element = document.getElementById(id);
  if (element) {
    element.value = value;
  }
}

function populateEventModel(eventModel = {}) {
  const options = { ...EVENT_MODEL_DEFAULTS, ...(eventModel || {}) };
  document.getElementById("event-random-probability").value = options.random_event_probability;
  document.getElementById("event-periodic-interval-mean").value = options.periodic_interval_mean;
  document.getElementById("event-periodic-interval-std").value = options.periodic_interval_std;
  document.getElementById("event-periodic-lead-mean").value = options.periodic_expected_lead_mean;
  document.getElementById("event-periodic-lead-std").value = options.periodic_expected_lead_std;
  document.getElementById("event-periodic-change-mean").value = options.periodic_change_mean;
  document.getElementById("event-periodic-change-std").value = options.periodic_change_std;
  document.getElementById("event-random-change-mean").value = options.random_change_mean;
  document.getElementById("event-random-change-std").value = options.random_change_std;
  document.getElementById("event-time-decay-coefficient").value = options.time_decay_coefficient;
  document.getElementById("event-time-decay-exponent").value = options.time_decay_exponent;
  document.getElementById("event-squared-error-coefficient").value = options.squared_error_coefficient;
  document.getElementById("event-squared-error-exponent").value = options.squared_error_exponent;
  document.getElementById("event-intercept").value = options.intercept;
  document.getElementById("event-no-effect-window-pct").value = options.no_effect_window_pct;
  document.getElementById("event-buy-prob-sensitivity").value = options.buy_probability_sensitivity;
  document.getElementById("event-offset-low-sensitivity").value = options.offset_low_sensitivity;
  document.getElementById("event-offset-high-sensitivity").value = options.offset_high_sensitivity;
  document.getElementById("event-offset-scale-sensitivity").value = options.offset_scale_sensitivity;
  document.getElementById("event-offset-shape-sensitivity").value = options.offset_shape_sensitivity;
  document.getElementById("event-offset-max-sensitivity").value = options.offset_max_sensitivity;
}

function populateAdaptiveExecution(adaptiveExecution = {}) {
  const options = { ...ADAPTIVE_EXECUTION_DEFAULTS, ...(adaptiveExecution || {}) };
  setSelectValue("adaptive-reference-mode", options.reference_price_mode);
  setElementValue("adaptive-min-offset", options.min_offset);
  setElementValue("adaptive-offset-decay", options.offset_decay_rate);
  setElementValue("adaptive-cooldown-ticks", options.cooldown_ticks);
  setElementValue("adaptive-hysteresis-ticks", options.hysteresis_ticks);
  setElementValue("adaptive-hysteresis-spread-weight", options.hysteresis_spread_weight);
  setElementValue("adaptive-hysteresis-volatility-weight", options.hysteresis_volatility_weight);
  setElementValue("adaptive-freeze-distance-ticks", options.freeze_distance_ticks);
  setElementValue("adaptive-freeze-min-ticks", options.freeze_min_ticks);
  setElementValue("adaptive-toward-fraction", options.toward_reprice_fraction);
  setElementValue("adaptive-away-fraction", options.away_reprice_fraction);
  setElementValue("adaptive-stage-boost", options.toward_stage_boost);
  setElementValue("adaptive-marketable-stage", options.marketable_stage);
  setElementValue("adaptive-cross-ticks", options.aggressive_cross_ticks);
  setElementValue("adaptive-max-reprices", options.max_reprice_count);
  setElementValue("adaptive-hard-cancel-age", options.hard_cancel_age);
  setElementValue("adaptive-urgency-scale", options.urgency_scale);
  setElementValue("adaptive-escalation-ages", (options.escalation_age_thresholds || []).join(", "));
  populateDistributionEditor("adaptiveOffset", options.initial_offset_distribution || ADAPTIVE_EXECUTION_DEFAULTS.initial_offset_distribution);
}

function buildEventModelFromForm() {
  const preserved = { ...(stateStore.config?.event_model || {}) };
  const debugControls = getValidationDebugControls();
  return {
    ...preserved,
    random_event_probability: getElementNumber("event-random-probability"),
    periodic_interval_mean: getElementNumber("event-periodic-interval-mean"),
    periodic_interval_std: getElementNumber("event-periodic-interval-std"),
    periodic_expected_lead_mean: getElementNumber("event-periodic-lead-mean"),
    periodic_expected_lead_std: getElementNumber("event-periodic-lead-std"),
    periodic_change_mean: getElementNumber("event-periodic-change-mean"),
    periodic_change_std: getElementNumber("event-periodic-change-std"),
    random_change_mean: getElementNumber("event-random-change-mean"),
    random_change_std: getElementNumber("event-random-change-std"),
    time_decay_coefficient: getElementNumber("event-time-decay-coefficient"),
    time_decay_exponent: getElementNumber("event-time-decay-exponent"),
    squared_error_coefficient: getElementNumber("event-squared-error-coefficient"),
    squared_error_exponent: getElementNumber("event-squared-error-exponent"),
    intercept: getElementNumber("event-intercept"),
    no_effect_window_pct: getElementNumber("event-no-effect-window-pct"),
    buy_probability_sensitivity: getElementNumber("event-buy-prob-sensitivity"),
    offset_low_sensitivity: getElementNumber("event-offset-low-sensitivity"),
    offset_high_sensitivity: getElementNumber("event-offset-high-sensitivity"),
    offset_scale_sensitivity: getElementNumber("event-offset-scale-sensitivity"),
    offset_shape_sensitivity: getElementNumber("event-offset-shape-sensitivity"),
    offset_max_sensitivity: getElementNumber("event-offset-max-sensitivity"),
    propagation_strength: debugControls.propagation_strength,
    return_feedback_strength: debugControls.return_feedback_strength,
    flow_skew_damping: debugControls.flow_skew_damping,
    return_feedback_damping: debugControls.return_feedback_damping,
    stability_volatility_floor: debugControls.stability_volatility_floor,
    stability_zscore_strength: debugControls.stability_zscore_strength,
    bias_reversal_damping: debugControls.bias_reversal_damping,
    default_persistent_unwind_ticks: debugControls.default_persistent_unwind_ticks,
  };
}

function parseAdaptiveThresholds(rawValue) {
  const fallback = ADAPTIVE_EXECUTION_DEFAULTS.escalation_age_thresholds.slice();
  const tokens = String(rawValue || "").split(",").map((token) => token.trim()).filter(Boolean);
  if (!tokens.length) return fallback;
  const values = tokens
    .map((token) => Number(token))
    .filter((value) => Number.isFinite(value))
    .map((value) => Math.max(0, Math.round(value)));
  return values.length ? values.sort((left, right) => left - right) : fallback;
}

function buildAdaptiveExecutionFromForm() {
  const spec = getDistributionSpec("adaptiveOffset");
  return {
    reference_price_mode: getElementValue("adaptive-reference-mode") || ADAPTIVE_EXECUTION_DEFAULTS.reference_price_mode,
    min_offset: getElementNumber("adaptive-min-offset"),
    offset_decay_rate: getElementNumber("adaptive-offset-decay"),
    hysteresis_ticks: getElementNumber("adaptive-hysteresis-ticks"),
    hysteresis_spread_weight: getElementNumber("adaptive-hysteresis-spread-weight"),
    hysteresis_volatility_weight: getElementNumber("adaptive-hysteresis-volatility-weight"),
    cooldown_ticks: getElementNumber("adaptive-cooldown-ticks"),
    freeze_distance_ticks: getElementNumber("adaptive-freeze-distance-ticks"),
    freeze_min_ticks: getElementNumber("adaptive-freeze-min-ticks"),
    toward_reprice_fraction: getElementNumber("adaptive-toward-fraction"),
    away_reprice_fraction: getElementNumber("adaptive-away-fraction"),
    toward_stage_boost: getElementNumber("adaptive-stage-boost"),
    max_reprice_count: getElementNumber("adaptive-max-reprices"),
    escalation_age_thresholds: parseAdaptiveThresholds(getElementValue("adaptive-escalation-ages")),
    marketable_stage: getElementNumber("adaptive-marketable-stage"),
    aggressive_cross_ticks: getElementNumber("adaptive-cross-ticks"),
    hard_cancel_age: getElementNumber("adaptive-hard-cancel-age"),
    urgency_scale: getElementNumber("adaptive-urgency-scale"),
    initial_offset_distribution: { kind: spec.kind, params: spec.params },
  };
}

function normalizeDistributionKind(kind) {
  const normalized = String(kind || "").toLowerCase();
  if (normalized.includes("power")) return "power";
  if (normalized.includes("weibull") || normalized.includes("webull") || normalized === "normal_abs") return "weibull";
  return "uniform";
}

function getDistributionEditor(editorKey) {
  return DISTRIBUTION_EDITORS[editorKey];
}

function distributionBackendKind(editorKey, uiKind) {
  const domain = getDistributionEditor(editorKey).domain;
  if (uiKind === "uniform") return `uniform_${domain}`;
  if (uiKind === "power") return `power_${domain}`;
  return `weibull_${domain}`;
}

function getDistributionFormValues(editorKey) {
  const editor = getDistributionEditor(editorKey);
  const container = document.getElementById(editor.containerId);
  const values = {};
  container.querySelectorAll("input[data-param]").forEach((input) => {
    if (input.value !== "") {
      values[input.dataset.param] = Number(input.value);
    }
  });
  return values;
}

function renderDistributionInputs(editorKey, uiKind, values = {}) {
  const editor = getDistributionEditor(editorKey);
  const select = document.getElementById(editor.selectId);
  const container = document.getElementById(editor.containerId);
  const defaults = editor.defaults[uiKind];
  const merged = { ...defaults, ...values };
  const fieldsForKind = editor.fields[uiKind];

  select.value = uiKind;
  container.innerHTML = fieldsForKind.map((field) => `
    <label>${field.label}<input type="number" data-editor="${editorKey}" data-param="${field.key}" step="${field.step}" value="${merged[field.key] ?? ""}"></label>
  `).join("");
}

function getDistributionSpec(editorKey) {
  const editor = getDistributionEditor(editorKey);
  const uiKind = document.getElementById(editor.selectId).value;
  const params = {};
  document.getElementById(editor.containerId).querySelectorAll("input[data-param]").forEach((input) => {
    if (input.value !== "") {
      params[input.dataset.param] = Number(input.value);
    }
  });
  return {
    uiKind,
    kind: distributionBackendKind(editorKey, uiKind),
    params,
  };
}

function populateDistributionEditor(editorKey, spec) {
  const editor = getDistributionEditor(editorKey);
  const uiKind = normalizeDistributionKind(spec?.kind ?? editor.defaultKind);
  renderDistributionInputs(editorKey, uiKind, spec?.params || {});
}

function populateForm(config) {
  fields.forEach((name) => setField(name, config[name]));
  setField("cooldown_low", config.cooldown_distribution?.params?.low ?? 0);
  setField("cooldown_high", config.cooldown_distribution?.params?.high ?? 3);
  setElementValue("hierarchy-config", JSON.stringify(config.hierarchy || {}, null, 2));
  populateDistributionEditor("orderSize", config.order_size_distribution);
  populateDistributionEditor("limitOffset", config.limit_offset_distribution);
  populateAdaptiveExecution(config.adaptive_execution);
  populateEventModel(config.event_model);
  renderDistributionPreview("orderSize");
  renderDistributionPreview("limitOffset");
  renderDistributionPreview("adaptiveOffset");
  renderEventEquationPreview();
}

function buildConfigFromForm() {
  const debugControls = getValidationDebugControls();
  const config = {};
  fields.forEach((name) => {
    config[name] = getNumber(name);
  });
  config.performance_tracking_enabled = Boolean(stateStore.startupHierarchy?.performanceTrackingEnabled);
  config.performance_history_length = Math.max(
    60,
    Number(stateStore.config?.performance_history_length || stateStore.defaultConfig?.performance_history_length || 240),
  );
  config.cooldown_distribution = {
    kind: "uniform_int",
    params: {
      low: getNumber("cooldown_low"),
      high: getNumber("cooldown_high"),
    },
  };
  config.order_size_distribution = (() => {
    const spec = getDistributionSpec("orderSize");
    return { kind: spec.kind, params: spec.params };
  })();
  config.limit_offset_distribution = (() => {
    const spec = getDistributionSpec("limitOffset");
    return { kind: spec.kind, params: spec.params };
  })();
  config.adaptive_execution = buildAdaptiveExecutionFromForm();
  config.event_model = buildEventModelFromForm();
  config.relationships = deepClone(stateStore.config?.relationships || stateStore.defaultConfig?.relationships || {});
  // Keep the browser form backward-compatible while allowing hierarchy edits through a single JSON block.
  config.hierarchy = (() => {
    const raw = getElementValue("hierarchy-config").trim();
    if (!raw) return null;

    let hierarchy;
    try {
      hierarchy = JSON.parse(raw);
    } catch (error) {
      throw new Error(`Hierarchy config must be valid JSON: ${error.message}`);
    }

    if (!hierarchy || typeof hierarchy !== "object" || Array.isArray(hierarchy)) {
      throw new Error("Hierarchy config must be a JSON object.");
    }

    const primaryAssetId = hierarchy.primary_asset_id ?? hierarchy.primaryAssetId ?? null;
    if (primaryAssetId && Array.isArray(hierarchy.nodes)) {
      hierarchy = {
        ...hierarchy,
        primary_asset_id: primaryAssetId,
        nodes: hierarchy.nodes.map((node) => (
          node?.id === primaryAssetId
            ? { ...node, initial_value: config.starting_price }
            : node
        )),
      };
    }

    return hierarchy;
  })();
  if (config.hierarchy) {
    config.hierarchy = applyGlobalEventSensitivity(config.hierarchy, debugControls.asset_event_sensitivity);
  }
  if (Array.isArray(config.event_model.event_types) && config.event_model.event_types.some((row) => row?.id === "validation_hybrid_news")) {
    config.event_model.event_types = [
      ...config.event_model.event_types.filter((row) => row?.id !== "validation_hybrid_news"),
      buildHybridValidationEventType(debugControls),
    ];
  }
  return config;
}

function populateValidationDebugControls(values = {}) {
  const merged = { ...VALIDATION_DEBUG_DEFAULTS, ...(values || {}) };
  setElementValue("debug-propagation-strength", merged.propagation_strength);
  setElementValue("debug-event-sensitivity", merged.asset_event_sensitivity);
  setElementValue("debug-feedback-strength", merged.return_feedback_strength);
  setElementValue("debug-flow-skew-damping", merged.flow_skew_damping);
  setElementValue("debug-feedback-damping", merged.return_feedback_damping);
  setElementValue("debug-stability-vol-floor", merged.stability_volatility_floor);
  setElementValue("debug-stability-zscore-strength", merged.stability_zscore_strength);
  setElementValue("debug-bias-reversal-damping", merged.bias_reversal_damping);
  setElementValue("debug-persistent-unwind", merged.default_persistent_unwind_ticks);
  setElementValue("debug-hybrid-band-start", merged.hybrid_band_start_pct);
  setElementValue("debug-hybrid-band-growth", merged.hybrid_band_growth_pct);
  setElementValue("debug-hybrid-pull-start", merged.hybrid_pull_start);
  setElementValue("debug-hybrid-pull-decay", merged.hybrid_pull_decay);
}

function getValidationDebugControls() {
  const numericOrDefault = (id, fallback) => {
    const value = Number(getElementValue(id));
    return Number.isFinite(value) ? value : fallback;
  };
  return {
    propagation_strength: numericOrDefault("debug-propagation-strength", VALIDATION_DEBUG_DEFAULTS.propagation_strength),
    asset_event_sensitivity: numericOrDefault("debug-event-sensitivity", VALIDATION_DEBUG_DEFAULTS.asset_event_sensitivity),
    return_feedback_strength: numericOrDefault("debug-feedback-strength", VALIDATION_DEBUG_DEFAULTS.return_feedback_strength),
    flow_skew_damping: numericOrDefault("debug-flow-skew-damping", VALIDATION_DEBUG_DEFAULTS.flow_skew_damping),
    return_feedback_damping: numericOrDefault("debug-feedback-damping", VALIDATION_DEBUG_DEFAULTS.return_feedback_damping),
    stability_volatility_floor: numericOrDefault(
      "debug-stability-vol-floor",
      VALIDATION_DEBUG_DEFAULTS.stability_volatility_floor,
    ),
    stability_zscore_strength: numericOrDefault(
      "debug-stability-zscore-strength",
      VALIDATION_DEBUG_DEFAULTS.stability_zscore_strength,
    ),
    bias_reversal_damping: numericOrDefault(
      "debug-bias-reversal-damping",
      VALIDATION_DEBUG_DEFAULTS.bias_reversal_damping,
    ),
    default_persistent_unwind_ticks: Math.max(
      0,
      Math.round(numericOrDefault("debug-persistent-unwind", VALIDATION_DEBUG_DEFAULTS.default_persistent_unwind_ticks)),
    ),
    hybrid_band_start_pct: numericOrDefault("debug-hybrid-band-start", VALIDATION_DEBUG_DEFAULTS.hybrid_band_start_pct),
    hybrid_band_growth_pct: numericOrDefault("debug-hybrid-band-growth", VALIDATION_DEBUG_DEFAULTS.hybrid_band_growth_pct),
    hybrid_pull_start: numericOrDefault("debug-hybrid-pull-start", VALIDATION_DEBUG_DEFAULTS.hybrid_pull_start),
    hybrid_pull_decay: numericOrDefault("debug-hybrid-pull-decay", VALIDATION_DEBUG_DEFAULTS.hybrid_pull_decay),
  };
}

function applyGlobalEventSensitivity(hierarchy, sensitivity) {
  if (!hierarchy || !Array.isArray(hierarchy.nodes)) {
    return hierarchy;
  }

  return {
    ...hierarchy,
    nodes: hierarchy.nodes.map((node) => (
      node.type !== "asset"
        ? { ...node }
        : {
            ...node,
            event_sensitivity: {
              ...(node.event_sensitivity || {}),
              transient_shock: sensitivity,
              scheduled_release: sensitivity,
              persistent_condition: sensitivity,
              validation_hybrid_news: sensitivity,
            },
          }
    )),
  };
}

function buildStartupMarketHierarchy(selection, assetSensitivity = 1.0) {
  const sectorCount = normalizeHierarchyCount(selection?.sectorCount, STARTUP_HIERARCHY_DEFAULTS.sectorCount, 12);
  const industriesPerSector = normalizeHierarchyCount(
    selection?.industriesPerSector,
    STARTUP_HIERARCHY_DEFAULTS.industriesPerSector,
    12,
  );
  const assetsPerIndustry = normalizeHierarchyCount(
    selection?.assetsPerIndustry,
    STARTUP_HIERARCHY_DEFAULTS.assetsPerIndustry,
    16,
  );
  const marketId = "market.mock";
  const nodes = [{ id: marketId, name: "Mock Equity Market", type: "market", initial_value: 100 }];
  let primaryAssetId = null;

  const generatedSectorName = (index) => `Sector ${index + 1}`;
  const generatedIndustryName = (sectorIndex, industryIndex) => `Industry ${sectorIndex + 1}.${industryIndex + 1}`;
  const generatedAssetName = (sectorIndex, industryIndex, assetIndex) => `Asset ${sectorIndex + 1}.${industryIndex + 1}.${assetIndex + 1}`;
  const generatedSymbol = (sectorIndex, industryIndex, assetIndex) =>
    `S${sectorIndex + 1}I${industryIndex + 1}A${assetIndex + 1}`;
  const generatedInitialValue = (sectorIndex, industryIndex, assetIndex) =>
    96 + sectorIndex * 6 + industryIndex * 2 + assetIndex * 1.5;

  for (let sectorIndex = 0; sectorIndex < sectorCount; sectorIndex += 1) {
    const sectorTemplate = MOCK_MARKET_BLUEPRINT[sectorIndex] || {
      id: `s${String(sectorIndex + 1).padStart(2, "0")}`,
      name: generatedSectorName(sectorIndex),
      industries: [],
    };
    const sectorToken = sectorTemplate.id || `s${String(sectorIndex + 1).padStart(2, "0")}`;
    const sectorId = `sector.${sectorToken}`;
    nodes.push({ id: sectorId, name: sectorTemplate.name || generatedSectorName(sectorIndex), type: "sector", parent_id: marketId });

    for (let industryIndex = 0; industryIndex < industriesPerSector; industryIndex += 1) {
      const industryTemplate = sectorTemplate.industries?.[industryIndex] || {
        id: `i${String(industryIndex + 1).padStart(2, "0")}`,
        name: generatedIndustryName(sectorIndex, industryIndex),
        assets: [],
      };
      const industryToken = industryTemplate.id || `i${String(industryIndex + 1).padStart(2, "0")}`;
      const industryId = `industry.${sectorToken}.${industryToken}`;
      nodes.push({
        id: industryId,
        name: industryTemplate.name || generatedIndustryName(sectorIndex, industryIndex),
        type: "industry",
        parent_id: sectorId,
      });

      for (let assetIndex = 0; assetIndex < assetsPerIndustry; assetIndex += 1) {
        const assetTemplate = industryTemplate.assets?.[assetIndex] || {
          id: `a${String(assetIndex + 1).padStart(2, "0")}`,
          name: generatedAssetName(sectorIndex, industryIndex, assetIndex),
          symbol: generatedSymbol(sectorIndex, industryIndex, assetIndex),
          initialValue: generatedInitialValue(sectorIndex, industryIndex, assetIndex),
        };
        const assetToken = assetTemplate.id || `a${String(assetIndex + 1).padStart(2, "0")}`;
        const assetId = `asset.${sectorToken}.${industryToken}.${assetToken}`;
        if (!primaryAssetId) {
          primaryAssetId = assetId;
        }
        nodes.push({
          id: assetId,
          name: assetTemplate.name || generatedAssetName(sectorIndex, industryIndex, assetIndex),
          type: "asset",
          parent_id: industryId,
          initial_value: assetTemplate.initialValue ?? generatedInitialValue(sectorIndex, industryIndex, assetIndex),
          metadata: {
            asset_id: assetTemplate.symbol || generatedSymbol(sectorIndex, industryIndex, assetIndex),
            display_name: assetTemplate.name || generatedAssetName(sectorIndex, industryIndex, assetIndex),
            asset_class: "equity",
          },
        });
      }
    }
  }

  return applyGlobalEventSensitivity(
    {
      primary_asset_id: primaryAssetId,
      nodes,
    },
    assetSensitivity,
  );
}

function buildMockMarketHierarchy(assetSensitivity = 1.0) {
  const marketId = "market.mock";
  const nodes = [{ id: marketId, name: "Mock Equity Market", type: "market", initial_value: 100 }];
  const sectorAssetIds = {};
  const industryAssetIds = {};
  const assetIds = [];
  let primaryAssetId = null;

  MOCK_MARKET_BLUEPRINT.forEach((sector) => {
    const sectorId = `sector.${sector.id}`;
    sectorAssetIds[sectorId] = [];
    nodes.push({ id: sectorId, name: sector.name, type: "sector", parent_id: marketId });

    sector.industries.forEach((industry) => {
      const industryId = `industry.${sector.id}.${industry.id}`;
      industryAssetIds[industryId] = [];
      nodes.push({ id: industryId, name: industry.name, type: "industry", parent_id: sectorId });

      industry.assets.forEach((asset) => {
        const assetId = `asset.${sector.id}.${industry.id}.${asset.id}`;
        if (!primaryAssetId) {
          primaryAssetId = assetId;
        }
        assetIds.push(assetId);
        sectorAssetIds[sectorId].push(assetId);
        industryAssetIds[industryId].push(assetId);
        nodes.push({
          id: assetId,
          name: asset.name,
          type: "asset",
          parent_id: industryId,
          initial_value: asset.initialValue,
          metadata: {
            asset_id: asset.symbol,
            display_name: asset.name,
            asset_class: "equity",
          },
        });
      });
    });
  });

  return {
    hierarchy: applyGlobalEventSensitivity(
      {
        primary_asset_id: primaryAssetId,
        nodes,
      },
      assetSensitivity,
    ),
    marketId,
    primaryAssetId,
    focusSectorId: "sector.tech",
    focusIndustryId: "industry.tech.software",
    focusAssetId: "asset.tech.software.alpha",
    sectorAssetIds,
    industryAssetIds,
    assetIds,
  };
}

function buildHybridValidationEventType(debug) {
  return {
    id: "validation_hybrid_news",
    name: "Validation Hybrid News",
    default_scope: "market",
    default_decay_mode: "time_decay",
    default_indifference_range_behavior: {
      kind: "linear_age_pct",
      initial_pct: debug.hybrid_band_start_pct,
      growth_pct: debug.hybrid_band_growth_pct,
    },
    default_pull_strength_behavior: {
      kind: "exponential_decay",
      initial_strength: debug.hybrid_pull_start,
      decay_rate: debug.hybrid_pull_decay,
    },
    default_distance_response_behavior: { kind: "linear", scale: 90.0 },
    default_asymmetry_behavior: {},
    default_sensitivity_mapping_key: "validation_hybrid_news",
  };
}

function buildScenarioBase(debug, overrides = {}) {
  const base = deepClone(stateStore.defaultConfig || {});
  base.rng_seed = overrides.rng_seed ?? 7;
  base.n_ticks = 0;
  base.performance_tracking_enabled = Boolean(stateStore.startupHierarchy?.performanceTrackingEnabled);
  base.performance_history_length = Math.max(
    60,
    Number(base.performance_history_length || stateStore.defaultConfig?.performance_history_length || 240),
  );
  base.starting_price = overrides.starting_price ?? 100;
  base.participant_slots = overrides.participant_slots ?? 90;
  base.action_probability = overrides.action_probability ?? 0.2;
  base.buy_probability = overrides.buy_probability ?? 0.5;
  base.market_order_ratio = overrides.market_order_ratio ?? 0.55;
  base.adaptive_order_ratio = overrides.adaptive_order_ratio ?? base.adaptive_order_ratio ?? 0.0;
  base.cancellation_probability = overrides.cancellation_probability ?? 0.08;
  base.bootstrap_book_levels = overrides.bootstrap_book_levels ?? 8;
  base.bootstrap_level_size = overrides.bootstrap_level_size ?? 120;
  base.bootstrap_price_step = overrides.bootstrap_price_step ?? 0.25;
  base.adaptive_execution = {
    ...deepClone(ADAPTIVE_EXECUTION_DEFAULTS),
    ...(base.adaptive_execution || {}),
    ...(overrides.adaptive_execution || {}),
  };
  base.hierarchy = overrides.hierarchy || buildMockMarketHierarchy(debug.asset_event_sensitivity).hierarchy;
  base.event_model = {
    ...(base.event_model || {}),
    random_event_probability: 0,
    periodic_interval_mean: 80,
    periodic_interval_std: 0,
    periodic_expected_lead_mean: 12,
    periodic_expected_lead_std: 0,
    periodic_change_mean: 0,
    periodic_change_std: 0,
    random_change_mean: 0,
    random_change_std: 0,
    propagation_strength: debug.propagation_strength,
    return_feedback_strength: debug.return_feedback_strength,
    flow_skew_damping: debug.flow_skew_damping,
    return_feedback_damping: debug.return_feedback_damping,
    stability_volatility_floor: debug.stability_volatility_floor,
    stability_zscore_strength: debug.stability_zscore_strength,
    bias_reversal_damping: debug.bias_reversal_damping,
    default_persistent_unwind_ticks: debug.default_persistent_unwind_ticks,
    event_types: [],
    event_definitions: [],
  };
  return base;
}

function buildValidationScenarios() {
  const debug = getValidationDebugControls();
  const mockMarket = buildMockMarketHierarchy(debug.asset_event_sensitivity);
  const singleAssetHierarchy = applyGlobalEventSensitivity(
    deepClone(stateStore.defaultConfig?.hierarchy || { primary_asset_id: "asset.mock", nodes: [] }),
    debug.asset_event_sensitivity,
  );
  const hybridEventType = buildHybridValidationEventType(debug);

  return {
    single_asset_baseline: {
      id: "single_asset_baseline",
      title: "Single-asset baseline compatibility",
      description: "Legacy-style single-asset run with one deterministic periodic release to verify backward compatibility and lead-in expectation handling without multi-asset propagation.",
      runSteps: 14,
      focusAssetId: "asset.mock",
      focusNodeId: "asset.mock",
      config: (() => {
        const config = buildScenarioBase(debug, {
          rng_seed: 101,
          hierarchy: singleAssetHierarchy,
          participant_slots: 80,
          bootstrap_book_levels: 6,
        });
        config.event_model.event_definitions = [
          {
            id: "baseline_release",
            name: "Baseline Release",
            event_type_id: "scheduled_release",
            mode: "scheduled_periodic",
            target_node_ids: ["asset.mock"],
            schedule: { kind: "interval", interval_mean: 9, interval_std: 0 },
            lead_in_settings: { lead_mean: 3, lead_std: 0 },
            expected_value_rules: { mode: "fixed_delta", value: 4 },
            realized_value_rules: { mode: "match_expectation" },
            source_label: "baseline",
          },
        ];
        return config;
      })(),
    },
    market_macro: {
      id: "market_macro",
      title: "Market-wide macro event affecting multiple assets",
      description: "A deterministic market-root hybrid-aging shock should propagate into every descendant asset and produce broad co-movement across sectors.",
      runSteps: 10,
      focusAssetId: mockMarket.focusAssetId,
      focusNodeId: mockMarket.marketId,
      config: (() => {
        const config = buildScenarioBase(debug, { rng_seed: 202 });
        config.event_model.event_types = [hybridEventType];
        config.event_model.event_definitions = [
          {
            id: "macro_shock",
            name: "Macro Shock",
            event_type_id: "validation_hybrid_news",
            mode: "transient_probabilistic",
            target_node_ids: [mockMarket.marketId],
            probability: 1,
            start_tick: 3,
            end_tick: 3,
            realized_value_rules: { mode: "fixed_delta", value: 10 },
            source_label: "macro",
          },
        ];
        return config;
      })(),
    },
    sector_specific: {
      id: "sector_specific",
      title: "Sector-specific event affecting one sector strongly",
      description: "A deterministic technology-sector shock should load heavily into technology descendants while leaving the energy branch largely untouched.",
      runSteps: 10,
      focusAssetId: mockMarket.focusAssetId,
      focusNodeId: mockMarket.focusSectorId,
      config: (() => {
        const config = buildScenarioBase(debug, { rng_seed: 303 });
        config.event_model.event_types = [hybridEventType];
        config.event_model.event_definitions = [
          {
            id: "tech_shock",
            name: "Technology Shock",
            event_type_id: "validation_hybrid_news",
            mode: "transient_probabilistic",
            target_node_ids: [mockMarket.focusSectorId],
            probability: 1,
            start_tick: 3,
            end_tick: 3,
            realized_value_rules: { mode: "fixed_delta", value: 8 },
            source_label: "tech",
          },
        ];
        return config;
      })(),
    },
    asset_periodic_earnings: {
      id: "asset_periodic_earnings",
      title: "Asset-specific periodic earnings event with lead-in expectation",
      description: "One asset publishes a scheduled earnings release with a deterministic lead-in expectation and a positive realized surprise on release.",
      runSteps: 12,
      focusAssetId: mockMarket.focusAssetId,
      focusNodeId: mockMarket.focusAssetId,
      config: (() => {
        const config = buildScenarioBase(debug, { rng_seed: 404 });
        config.event_model.event_definitions = [
          {
            id: "alpha_earnings",
            name: "Alpha Earnings",
            event_type_id: "scheduled_release",
            mode: "scheduled_periodic",
            target_node_ids: [mockMarket.focusAssetId],
            schedule: { kind: "interval", interval_mean: 8, interval_std: 0 },
            lead_in_settings: { lead_mean: 3, lead_std: 0 },
            expected_value_rules: { mode: "fixed_delta", value: 6 },
            realized_value_rules: { mode: "expected_plus_normal", mean: 2, std: 0 },
            source_label: "earnings",
          },
        ];
        return config;
      })(),
    },
    persistent_war_peace: {
      id: "persistent_war_peace",
      title: "Persistent event activation/deactivation (war -> peace)",
      description: "A persistent market condition activates as a negative war state, remains active for several ticks, then unwinds after a peace event.",
      runSteps: Math.max(14, debug.default_persistent_unwind_ticks + 9),
      focusAssetId: mockMarket.focusAssetId,
      focusNodeId: mockMarket.marketId,
      config: (() => {
        const config = buildScenarioBase(debug, { rng_seed: 505 });
        config.event_model.event_definitions = [
          {
            id: "war_on",
            name: "War Declared",
            event_type_id: "persistent_condition",
            mode: "persistent_activation",
            target_node_ids: [mockMarket.marketId],
            probability: 1,
            start_tick: 2,
            end_tick: 2,
            persistent_key: "war",
            realized_value_rules: { mode: "fixed_delta", value: -12 },
            source_label: "war",
          },
          {
            id: "peace",
            name: "Peace Treaty",
            event_type_id: "persistent_condition",
            mode: "persistent_deactivation",
            target_node_ids: [mockMarket.marketId],
            probability: 1,
            start_tick: 7,
            end_tick: 7,
            persistent_key: "war",
            persistent_unwind_behavior: { mode: "proportional", ticks: debug.default_persistent_unwind_ticks },
            source_label: "peace",
          },
        ];
        return config;
      })(),
    },
    parent_feedback_only: {
      id: "parent_feedback_only",
      title: "Parent-return feedback with no fresh event",
      description: "No event definitions are active. Any non-zero feedback term should come from lagged parent returns rather than same-tick or fresh-event circularity.",
      runSteps: 18,
      focusAssetId: mockMarket.focusAssetId,
      focusNodeId: mockMarket.focusIndustryId,
      config: (() => {
        const config = buildScenarioBase(debug, {
          rng_seed: 606,
          participant_slots: 140,
          action_probability: 0.34,
          buy_probability: 0.6,
          market_order_ratio: 0.52,
          bootstrap_book_levels: 10,
        });
        config.event_model.event_definitions = [];
        config.event_model.event_types = [];
        return config;
      })(),
    },
  };
}

function getValidationScenarioMap() {
  return buildValidationScenarios();
}

function getSelectedScenario() {
  const scenarios = getValidationScenarioMap();
  return scenarios[stateStore.validation.scenarioId] || Object.values(scenarios)[0];
}

function scenarioFromRunContext() {
  const scenarios = getValidationScenarioMap();
  const scenarioId = stateStore.validation.lastRunScenarioId || stateStore.validation.loadedScenarioId || stateStore.validation.scenarioId;
  return scenarios[scenarioId] || null;
}

function nodeHistoryPoint(row, nodeId) {
  return row?.node_series?.[nodeId] || null;
}

function latestHistoryPoint(history, predicate) {
  for (let index = history.length - 1; index >= 0; index -= 1) {
    if (predicate(history[index])) {
      return history[index];
    }
  }
  return null;
}

function validationResult(label, passed, detail) {
  return { label, passed, detail };
}

function evaluateScenarioAssertions(state, scenario) {
  if (!scenario || !state) return [];
  const history = state.history || [];
  const assets = state.hierarchy?.asset_ids || state.hierarchy?.assetIds || [];
  const health = state.hierarchy_health || {};
  const mockMarket = buildMockMarketHierarchy(1.0);
  const focusAssetId = scenario.focusAssetId || mockMarket.focusAssetId;
  const focusNodeId = scenario.focusNodeId || mockMarket.focusNodeId;
  const techAssetIds = mockMarket.sectorAssetIds[mockMarket.focusSectorId] || [];
  const offSectorAssetIds = assets.filter((assetId) => !techAssetIds.includes(assetId));
  const focusIndustryPeerIds = (mockMarket.industryAssetIds[mockMarket.focusIndustryId] || []).filter((assetId) => assetId !== focusAssetId);

  if (scenario.id === "single_asset_baseline") {
    const leadInSeen = history.some((row) => nodeHistoryPoint(row, "asset.mock")?.expected_event_value !== null && nodeHistoryPoint(row, "asset.mock")?.expected_event_value !== undefined);
    const releaseSeen = history.some((row) => Math.abs(nodeHistoryPoint(row, "asset.mock")?.modifier?.surprise_term || 0) < 1e-9 && nodeHistoryPoint(row, "asset.mock")?.event_current_value > 100);
    return [
      validationResult("Single asset hierarchy remains valid", assets.length === 1, `asset count ${assets.length}`),
      validationResult("Lead-in expectation appears before release", leadInSeen, leadInSeen ? "expected value observed in history" : "no lead-in expectation found"),
      validationResult("Periodic release still realizes in single-asset mode", releaseSeen, releaseSeen ? "realized event current value observed" : "release not observed yet"),
    ];
  }

  if (scenario.id === "market_macro") {
    const strongest = latestHistoryPoint(history, (row) => assets.every((assetId) => Math.abs(nodeHistoryPoint(row, assetId)?.modifier?.propagated_event_term || 0) > 0.005));
    const sameSign = strongest
      ? assets.every((assetId) => Math.sign(nodeHistoryPoint(strongest, assetId)?.modifier?.propagated_event_term || 0) === Math.sign(nodeHistoryPoint(strongest, assets[0])?.modifier?.propagated_event_term || 0))
      : false;
    return [
      validationResult("Macro event reaches every asset", Boolean(strongest), strongest ? `tick ${strongest.tick}` : "no tick with broad propagated impact"),
      validationResult("Assets move in the same event direction", sameSign, sameSign ? "all asset event terms share a sign" : "asset directions diverged"),
      validationResult("Health panel shows all assets active", (health.assets || []).length === assets.length, `health assets ${health.assets?.length || 0}`),
    ];
  }

  if (scenario.id === "sector_specific") {
    const target = latestHistoryPoint(history, (row) => Math.abs(nodeHistoryPoint(row, focusAssetId)?.modifier?.propagated_event_term || 0) > 0.01);
    const tech = target
      ? Math.max(...techAssetIds.map((assetId) => Math.abs(nodeHistoryPoint(target, assetId)?.modifier?.propagated_event_term || 0)), 0)
      : 0;
    const energy = target
      ? Math.max(...offSectorAssetIds.map((assetId) => Math.abs(nodeHistoryPoint(target, assetId)?.modifier?.propagated_event_term || 0)), 0)
      : 0;
    return [
      validationResult("Tech descendants receive the sector shock", tech > 0.01, target ? `max tech term ${formatNumber(tech, 3)}` : "shock not found"),
      validationResult("Off-sector descendants stay comparatively quiet", target ? tech > energy * 2.5 : false, target ? `tech ${formatNumber(tech, 3)} vs off-sector ${formatNumber(energy, 3)}` : "no sector impact sampled"),
      validationResult("Three-sector market is present", ["sector.tech", "sector.health", "sector.energy"].every((sectorId) => (health.sectors || []).some((row) => row.node_id === sectorId)), `sector count ${health.sectors?.length || 0}`),
    ];
  }

  if (scenario.id === "asset_periodic_earnings") {
    const leadInSeen = history.some((row) => nodeHistoryPoint(row, focusAssetId)?.expected_event_value !== null && nodeHistoryPoint(row, focusAssetId)?.expected_event_value !== undefined);
    const surprisePeak = Math.max(...history.map((row) => Math.abs(nodeHistoryPoint(row, focusAssetId)?.modifier?.surprise_term || 0)), 0);
    const peersPeak = Math.max(
      ...history.flatMap((row) => focusIndustryPeerIds.map((assetId) => Math.abs(nodeHistoryPoint(row, assetId)?.modifier?.surprise_term || 0))),
      0,
    );
    return [
      validationResult("Lead-in expectation is visible", leadInSeen, leadInSeen ? "expected value entered history" : "no expectation lead-in found"),
      validationResult("Selected asset receives realized surprise", surprisePeak > 0.01, `peak surprise ${formatNumber(surprisePeak, 3)}`),
      validationResult("Selected asset dominates peer surprise load", surprisePeak > peersPeak * 2, `focus ${formatNumber(surprisePeak, 3)} vs peers ${formatNumber(peersPeak, 3)}`),
    ];
  }

  if (scenario.id === "persistent_war_peace") {
    const activeTick = history.find((row) => (row.system_metrics?.active_persistent_event_count || 0) > 0);
    const unwindTick = history.find((row) => (nodeHistoryPoint(row, focusNodeId)?.persistent_state_effect || 0) !== 0 && (nodeHistoryPoint(row, focusNodeId)?.active_persistent_count || 0) > 0);
    const clearedTick = latestHistoryPoint(history, (row) => (row.system_metrics?.active_persistent_event_count || 0) === 0 && Math.abs(nodeHistoryPoint(row, focusNodeId)?.persistent_state_effect || 0) < 1e-9);
    return [
      validationResult("Persistent state activates", Boolean(activeTick), activeTick ? `tick ${activeTick.tick}` : "persistent activation not observed"),
      validationResult("Persistent effect remains active before unwind completes", Boolean(unwindTick), unwindTick ? `effect ${formatNumber(nodeHistoryPoint(unwindTick, focusNodeId)?.persistent_state_effect, 2)}` : "no active persistent contribution found"),
      validationResult("Peace event fully unwinds the persistent state", Boolean(clearedTick), clearedTick ? `cleared by tick ${clearedTick.tick}` : "persistent contribution still active"),
    ];
  }

  if (scenario.id === "parent_feedback_only") {
    const feedbackOnlyTick = history.find((row) => (
      (row.system_metrics?.active_transient_event_count || 0) === 0
      && (row.system_metrics?.active_persistent_event_count || 0) === 0
      && Math.abs(nodeHistoryPoint(row, focusAssetId)?.modifier?.return_feedback_term || 0) > 0.005
    ));
    const sameTickEventLeak = history.some((row) => (
      (row.system_metrics?.active_transient_event_count || 0) > 0
      && Math.abs(nodeHistoryPoint(row, focusAssetId)?.modifier?.return_feedback_term || 0) > 0.05
    ));
    return [
      validationResult("Feedback appears without fresh events", Boolean(feedbackOnlyTick), feedbackOnlyTick ? `tick ${feedbackOnlyTick.tick}` : "no feedback-only tick found"),
      validationResult("Scenario keeps event counts at zero", history.every((row) => (row.system_metrics?.active_transient_event_count || 0) === 0 && (row.system_metrics?.active_persistent_event_count || 0) === 0), "transient and persistent counts should stay zero"),
      validationResult("Lagged feedback stays separated from event flow", !sameTickEventLeak, sameTickEventLeak ? "unexpected event/feedback overlap detected" : "no fresh-event overlap"),
    ];
  }

  return [];
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || payload.error || `Request failed with status ${response.status}`);
  }
  return payload;
}

function trimRows(rows, limit) {
  if (!Array.isArray(rows)) return [];
  if (!limit || rows.length <= limit) return rows.slice();
  return rows.slice(-limit);
}

function mergeHistoryRows(currentRows, incomingRows, limit) {
  const byTick = new Map();
  [...(currentRows || []), ...(incomingRows || [])].forEach((row) => {
    if (row && row.tick !== undefined) {
      byTick.set(row.tick, row);
    }
  });
  const merged = Array.from(byTick.values()).sort((left, right) => left.tick - right.tick);
  return trimRows(merged, limit);
}

function latestHistoryRow(state) {
  const history = state?.history || [];
  return history.length ? history[history.length - 1] : null;
}

function simulationStateFromNodeRuntime(point, fallback = {}) {
  const modifier = point?.modifier || {};
  return {
    ...fallback,
    current_value: point?.current_value ?? fallback.current_value,
    index_proxy: point?.current_value ?? fallback.index_proxy,
    previous_return: point?.lagged_return ?? fallback.previous_return,
    lagged_return: point?.lagged_return ?? fallback.lagged_return,
    current_return: point?.current_return ?? fallback.current_return,
    aggregated_child_return: point?.aggregated_child_return ?? fallback.aggregated_child_return,
    active_modifier_summary: {
      ...(fallback.active_modifier_summary || {}),
      net_bias: modifier.net_bias ?? fallback.active_modifier_summary?.net_bias ?? 0,
      propagated_event_term: modifier.propagated_event_term ?? fallback.active_modifier_summary?.propagated_event_term ?? 0,
      return_feedback_term: modifier.return_feedback_term ?? fallback.active_modifier_summary?.return_feedback_term ?? 0,
      transient_term: modifier.transient_term ?? fallback.active_modifier_summary?.transient_term ?? 0,
      expected_term: modifier.expected_term ?? fallback.active_modifier_summary?.expected_term ?? 0,
      surprise_term: modifier.surprise_term ?? fallback.active_modifier_summary?.surprise_term ?? 0,
      persistent_term: modifier.persistent_term ?? fallback.active_modifier_summary?.persistent_term ?? 0,
      source_count: modifier.source_count ?? fallback.active_modifier_summary?.source_count ?? 0,
      feedback_source_count: modifier.feedback_source_count ?? fallback.active_modifier_summary?.feedback_source_count ?? 0,
      active_transient_count: point?.active_transient_count ?? fallback.active_modifier_summary?.active_transient_count ?? 0,
      active_persistent_count: point?.active_persistent_count ?? fallback.active_modifier_summary?.active_persistent_count ?? 0,
      scheduled_count: point?.scheduled_count ?? fallback.active_modifier_summary?.scheduled_count ?? 0,
    },
  };
}

function mergeHierarchyRuntimeState(hierarchy, nodeRuntimeState = null) {
  if (!hierarchy?.nodes?.length || !nodeRuntimeState) {
    return hierarchy;
  }
  return {
    ...hierarchy,
    nodes: hierarchy.nodes.map((node) => {
      const runtimePoint = nodeRuntimeState[node.id];
      if (!runtimePoint) return node;
      return {
        ...node,
        simulation_state: simulationStateFromNodeRuntime(runtimePoint, node.simulation_state || {}),
      };
    }),
  };
}

function buildHierarchyHealthFromRuntime(nodeRuntimeState, eventState = null, fallback = null) {
  if (!nodeRuntimeState) {
    return fallback || {};
  }

  const rows = Object.values(nodeRuntimeState).map((point) => ({ ...point }));
  const rowsForType = (nodeType) => rows
    .filter((row) => row.node_type === nodeType)
    .sort((left, right) => {
      const leftKey = `${left.node_name || ""}|${left.node_id || ""}`;
      const rightKey = `${right.node_name || ""}|${right.node_id || ""}`;
      return leftKey.localeCompare(rightKey);
    });

  return {
    active_transient_event_count: eventState?.active_transient_events?.length || 0,
    active_persistent_event_count: eventState?.active_persistent_events?.length || 0,
    scheduled_event_count: eventState?.scheduled_upcoming_events?.length || 0,
    active_signal_count: eventState?.signals?.length || 0,
    markets: rowsForType("market"),
    sectors: rowsForType("sector"),
    industries: rowsForType("industry"),
    assets: rowsForType("asset"),
  };
}

function mergeDeltaState(delta) {
  const current = stateStore.state;
  const historyWindowLimit = Math.max(CLIENT_HISTORY_LIMIT, delta.history_window_limit ?? current?.history_window_limit ?? 0);
  const {
    history_delta: historyDelta = [],
    focused_asset_id: focusedAssetId = null,
    focused_participant_state: focusedParticipantState = null,
    focused_book: focusedBook = null,
    focused_order_sessions: focusedOrderSessions = null,
    focused_recent_orders: focusedRecentOrders = null,
    focused_recent_fills: focusedRecentFills = null,
    focused_recent_cancellations: focusedRecentCancellations = null,
    focused_recent_rejections: focusedRecentRejections = null,
    node_runtime_state: nodeRuntimeState = null,
    ...rest
  } = delta;

  if (!current) {
    const initial = {
      ...rest,
      history: trimRows(historyDelta, historyWindowLimit),
      history_window_limit: historyWindowLimit,
    };
    if (focusedAssetId && focusedBook) {
      initial.books_by_asset = { [focusedAssetId]: focusedBook };
    }
    if (focusedAssetId && focusedOrderSessions !== null) {
      initial.order_sessions_by_asset = { [focusedAssetId]: focusedOrderSessions };
    }
    if (focusedAssetId && focusedParticipantState) {
      initial.participant_state_by_asset = { [focusedAssetId]: focusedParticipantState };
    }
    if (focusedAssetId && focusedRecentOrders !== null) {
      initial.recent_orders_by_asset = { [focusedAssetId]: focusedRecentOrders };
    }
    if (focusedAssetId && focusedRecentFills !== null) {
      initial.recent_fills_by_asset = { [focusedAssetId]: focusedRecentFills };
    }
    if (focusedAssetId && focusedRecentCancellations !== null) {
      initial.recent_cancellations_by_asset = { [focusedAssetId]: focusedRecentCancellations };
    }
    if (focusedAssetId && focusedRecentRejections !== null) {
      initial.recent_rejections_by_asset = { [focusedAssetId]: focusedRecentRejections };
    }
    if (focusedRecentOrders !== null) initial.recent_orders = focusedRecentOrders;
    if (focusedRecentFills !== null) initial.recent_fills = focusedRecentFills;
    if (focusedRecentCancellations !== null) initial.recent_cancellations = focusedRecentCancellations;
    if (focusedRecentRejections !== null) initial.recent_rejections = focusedRecentRejections;
    if (nodeRuntimeState !== null) initial.node_runtime_state = nodeRuntimeState;
    return initial;
  }

  if (delta.session_id !== undefined && current.session_id !== undefined && delta.session_id !== current.session_id) {
    return null;
  }

  if ((delta.tick ?? 0) < (current.tick ?? 0)) {
    return null;
  }

  const merged = {
    ...current,
    ...rest,
    config: rest.config || current.config,
    history: mergeHistoryRows(current.history || [], historyDelta, historyWindowLimit),
    history_window_limit: historyWindowLimit,
  };
  if (focusedAssetId && focusedBook) {
    merged.books_by_asset = {
      ...(current.books_by_asset || {}),
      [focusedAssetId]: focusedBook,
    };
  }
  if (focusedAssetId && focusedOrderSessions !== null) {
    merged.order_sessions_by_asset = {
      ...(current.order_sessions_by_asset || {}),
      [focusedAssetId]: focusedOrderSessions,
    };
  }
  if (focusedAssetId && focusedParticipantState) {
    merged.participant_state_by_asset = {
      ...(current.participant_state_by_asset || {}),
      [focusedAssetId]: focusedParticipantState,
    };
  }
  if (focusedAssetId && focusedRecentOrders !== null) {
    merged.recent_orders_by_asset = {
      ...(current.recent_orders_by_asset || {}),
      [focusedAssetId]: focusedRecentOrders,
    };
  }
  if (focusedAssetId && focusedRecentFills !== null) {
    merged.recent_fills_by_asset = {
      ...(current.recent_fills_by_asset || {}),
      [focusedAssetId]: focusedRecentFills,
    };
  }
  if (focusedAssetId && focusedRecentCancellations !== null) {
    merged.recent_cancellations_by_asset = {
      ...(current.recent_cancellations_by_asset || {}),
      [focusedAssetId]: focusedRecentCancellations,
    };
  }
  if (focusedAssetId && focusedRecentRejections !== null) {
    merged.recent_rejections_by_asset = {
      ...(current.recent_rejections_by_asset || {}),
      [focusedAssetId]: focusedRecentRejections,
    };
  }
  if (focusedRecentOrders !== null) merged.recent_orders = focusedRecentOrders;
  if (focusedRecentFills !== null) merged.recent_fills = focusedRecentFills;
  if (focusedRecentCancellations !== null) merged.recent_cancellations = focusedRecentCancellations;
  if (focusedRecentRejections !== null) merged.recent_rejections = focusedRecentRejections;
  if (nodeRuntimeState !== null) merged.node_runtime_state = nodeRuntimeState;
  return merged;
}

function normalizeState(state) {
  if (!state) return state;
  const normalized = {
    ...state,
    history: trimRows(state.history || [], Math.max(CLIENT_HISTORY_LIMIT, state.history_window_limit || 0)),
    history_window_limit: Math.max(CLIENT_HISTORY_LIMIT, state.history_window_limit || 0),
  };
  normalized.hierarchy = mergeHierarchyRuntimeState(normalized.hierarchy, normalized.node_runtime_state);
  normalized.hierarchy_health = buildHierarchyHealthFromRuntime(
    normalized.node_runtime_state,
    normalized.event_state,
    normalized.hierarchy_health,
  );
  return normalized;
}

function ancestorPathIds(state, nodeId) {
  const ids = [];
  const nodeMap = hierarchyNodeMap(state);
  let current = nodeId ? nodeMap.get(nodeId) : null;
  while (current) {
    ids.push(current.id);
    current = current.parent_id ? nodeMap.get(current.parent_id) : null;
  }
  return ids;
}

function requestedHistoryNodeIds(state) {
  const ids = new Set();
  const addPath = (nodeId) => ancestorPathIds(state, nodeId).forEach((id) => ids.add(id));

  addPath(primaryAssetId(state));
  addPath(selectedInspectionNodeId(state));
  addPath(chartFocusAssetId(state));
  addPath(chartFocusNodeId(state));
  addPath(stateStore.validation.selectedAssetId);
  addPath(stateStore.validation.selectedNodeId);

  if (scenarioFromRunContext()) {
    hierarchyNodes(state).forEach((node) => ids.add(node.id));
  }

  return Array.from(ids);
}

function clearSyncTimer() {
  if (stateStore.syncTimer !== null) {
    window.clearTimeout(stateStore.syncTimer);
    stateStore.syncTimer = null;
  }
}

function getDesiredPollIntervalMs() {
  const ticksPerSecond = stateStore.state?.runtime?.ticks_per_second ?? getTicksPerSecond();
  return clamp(1000 / Math.max(ticksPerSecond || 1, 1), MIN_POLL_INTERVAL_MS, MAX_POLL_INTERVAL_MS);
}

function scheduleStateSync() {
  clearSyncTimer();
  if (!stateStore.state?.runtime?.is_running) {
    return;
  }
  stateStore.syncTimer = window.setTimeout(() => {
    syncDelta().catch(() => {
      scheduleStateSync();
    });
  }, getDesiredPollIntervalMs());
}

function getLinearTicks(minValue, maxValue, count, roundToInteger = false) {
  if (!Number.isFinite(minValue) || !Number.isFinite(maxValue)) return [];
  if (minValue === maxValue) {
    return [roundToInteger ? Math.round(minValue) : minValue];
  }
  const ticks = Array.from({ length: count }, (_, index) => {
    const value = minValue + (maxValue - minValue) * (index / Math.max(count - 1, 1));
    return roundToInteger ? Math.round(value) : value;
  });
  return Array.from(new Set(ticks));
}

function resolveViewport(history) {
  if (!history || !history.length) {
    return null;
  }

  const firstTick = history[0].tick;
  const lastTick = history[history.length - 1].tick;
  const availableSpan = Math.max(1, lastTick - firstTick + 1);
  const minSpan = Math.min(MIN_VIEW_TICKS, availableSpan);
  const requestedSpan = Math.round(stateStore.view.spanTicks || DEFAULT_VIEW_TICKS);
  let spanTicks = clamp(requestedSpan, minSpan, availableSpan);
  let startTick;
  let endTick;

  if (stateStore.view.autoFollow) {
    endTick = lastTick;
    startTick = Math.max(firstTick, endTick - spanTicks + 1);
  } else {
    const maxStartTick = Math.max(firstTick, lastTick - spanTicks + 1);
    startTick = clamp(
      Math.round(stateStore.view.startTick ?? Math.max(firstTick, lastTick - spanTicks + 1)),
      firstTick,
      maxStartTick,
    );
    endTick = Math.min(lastTick, startTick + spanTicks - 1);
  }

  spanTicks = Math.max(1, endTick - startTick + 1);
  stateStore.view.startTick = startTick;
  stateStore.view.spanTicks = spanTicks;

  return {
    firstTick,
    lastTick,
    startTick,
    endTick,
    spanTicks,
    showsLatest: endTick >= lastTick,
  };
}

function getVisibleHistory(state) {
  const history = state?.history || [];
  const viewport = resolveViewport(history);
  if (!viewport) {
    return { history: [], viewport: null };
  }
  return {
    history: history.filter((row) => row.tick >= viewport.startTick && row.tick <= viewport.endTick),
    viewport,
  };
}

function resetViewport(autoFollow = true) {
  stateStore.view.autoFollow = autoFollow;
  stateStore.view.startTick = null;
  stateStore.view.spanTicks = DEFAULT_VIEW_TICKS;
  if (stateStore.state) {
    renderCharts(stateStore.state);
  }
}

function zoomViewport(anchorTick, factor) {
  const history = stateStore.state?.history || [];
  const viewport = resolveViewport(history);
  if (!viewport) return;

  const availableSpan = Math.max(1, viewport.lastTick - viewport.firstTick + 1);
  const minSpan = Math.min(MIN_VIEW_TICKS, availableSpan);
  const targetSpan = clamp(Math.round(viewport.spanTicks * factor), minSpan, availableSpan);
  const anchorRatio = clamp((anchorTick - viewport.startTick) / Math.max(viewport.spanTicks - 1, 1), 0, 1);
  const maxStartTick = Math.max(viewport.firstTick, viewport.lastTick - targetSpan + 1);
  const startTick = clamp(
    Math.round(anchorTick - anchorRatio * (targetSpan - 1)),
    viewport.firstTick,
    maxStartTick,
  );

  stateStore.view.autoFollow = false;
  stateStore.view.startTick = startTick;
  stateStore.view.spanTicks = targetSpan;
  renderCharts(stateStore.state);
}

function panViewport(deltaTicks) {
  const history = stateStore.state?.history || [];
  const viewport = resolveViewport(history);
  if (!viewport) return;

  const maxStartTick = Math.max(viewport.firstTick, viewport.lastTick - viewport.spanTicks + 1);
  const currentStartTick = viewport.startTick;
  stateStore.view.autoFollow = false;
  stateStore.view.startTick = clamp(Math.round(currentStartTick + deltaTicks), viewport.firstTick, maxStartTick);
  renderCharts(stateStore.state);
}

function getChartPlot(kind, svg) {
  const [,, rawWidth, rawHeight] = svg.getAttribute("viewBox").split(" ").map(Number);
  if (kind === "price") {
    return { left: 64, right: rawWidth - 24, top: 26, bottom: rawHeight - 46, width: rawWidth, height: rawHeight };
  }
  return { left: 64, right: rawWidth - 24, top: 24, bottom: rawHeight - 42, width: rawWidth, height: rawHeight };
}

function pointerTickFromEvent(event, svg, kind) {
  const history = stateStore.state?.history || [];
  const viewport = resolveViewport(history);
  if (!viewport) return null;

  const plot = getChartPlot(kind, svg);
  const rect = svg.getBoundingClientRect();
  const svgX = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * plot.width;
  if (svgX < plot.left || svgX > plot.right) {
    return null;
  }
  const ratio = (svgX - plot.left) / Math.max(plot.right - plot.left, 1);
  return viewport.startTick + ratio * Math.max(viewport.spanTicks - 1, 1);
}

function formatNumber(value, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return "--";
  return Number(value).toFixed(digits);
}

function formatSignedNumber(value, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return "--";
  const numeric = Number(value);
  return `${numeric >= 0 ? "+" : ""}${numeric.toFixed(digits)}`;
}

function formatTickLimit(limit) {
  return limit === 0 ? "Unbounded" : String(limit);
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function makeScale(domainMin, domainMax, rangeMin, rangeMax) {
  const safeMax = domainMax === domainMin ? domainMin + 1 : domainMax;
  return (value) => rangeMin + ((value - domainMin) / (safeMax - domainMin)) * (rangeMax - rangeMin);
}

function shapeBiasFactor(skewStrength, side, buyProbability) {
  if (!skewStrength || !side) return 1;
  const buyBias = clamp((buyProbability ?? 0.5) - 0.5, -0.49, 0.49);
  const sideSign = side === "buy" ? -1 : 1;
  return Math.exp(sideSign * 2 * buyBias * skewStrength);
}

function effectiveDistributionShape(uiKind, params, side, buyProbability) {
  const skew = Number(params.buy_probability_skew || 0);
  const factor = shapeBiasFactor(skew, side, buyProbability);
  if (uiKind === "power") {
    return Math.max(0.05, Math.min(25, Number(params.alpha || 1) * factor));
  }
  if (uiKind === "weibull") {
    return Math.max(0.05, Math.min(25, Number(params.shape || 1) / Math.max(factor, 1e-9)));
  }
  return null;
}

function previewRange(spec, editorKey) {
  const { uiKind, params } = spec;
  if (uiKind === "uniform" || uiKind === "power") {
    return [Number(params.low || 0), Number(params.high || params.low || 1)];
  }
  const low = Number(params.low || 0);
  const scale = Number(params.scale || (editorKey === "orderSize" ? 6 : 0.5));
  const max = params.max !== undefined ? Number(params.max) : low + scale * 5;
  return [low, Math.max(low + 1e-6, max)];
}

function densityAt(spec, x, side, buyProbability) {
  const { uiKind, params } = spec;
  if (uiKind === "uniform") {
    const low = Number(params.low || 0);
    const high = Number(params.high || low);
    const span = Math.max(1e-9, high - low);
    return x < low || x > high ? 0 : 1 / span;
  }

  if (uiKind === "power") {
    const low = Number(params.low || 0);
    const high = Number(params.high || low);
    const span = Math.max(1e-9, high - low);
    if (x < low || x > high) return 0;
    const alpha = effectiveDistributionShape(uiKind, params, side, buyProbability);
    const t = clamp((x - low) / span, 1e-6, 1);
    return (alpha * Math.pow(t, alpha - 1)) / span;
  }

  const low = Number(params.low || 0);
  const max = params.max !== undefined ? Number(params.max) : Infinity;
  if (x < low || x > max) return 0;
  const scale = Math.max(1e-9, Number(params.scale || 1));
  const shape = effectiveDistributionShape(uiKind, params, side, buyProbability);
  const z = Math.max(1e-6, x - low);
  const scaled = z / scale;
  return (shape / scale) * Math.pow(scaled, shape - 1) * Math.exp(-Math.pow(scaled, shape));
}

function renderPreviewChart(svgId, seriesList, xMin, xMax) {
  const svg = document.getElementById(svgId);
  clearSvg(svg);

  const width = Number(svg.getAttribute("viewBox").split(" ")[2]);
  const height = Number(svg.getAttribute("viewBox").split(" ")[3]);
  const margins = { top: 16, right: 16, bottom: 28, left: 36 };
  const plotLeft = margins.left;
  const plotRight = width - margins.right;
  const plotTop = margins.top;
  const plotBottom = height - margins.bottom;
  const plotWidth = plotRight - plotLeft;
  const plotHeight = plotBottom - plotTop;

  if (!seriesList.length) {
    svg.appendChild(svgElement("text", { x: width / 2, y: height / 2, "text-anchor": "middle", fill: "#97a5b3", "font-size": 12 }));
    svg.lastChild.textContent = "No preview data";
    return;
  }

  const maxY = Math.max(1e-9, ...seriesList.flatMap((series) => series.points.map((point) => point.y)));
  const xScale = makeScale(xMin, xMax, plotLeft, plotRight);
  const yScale = makeScale(0, maxY, plotBottom, plotTop);

  for (let i = 0; i <= 4; i += 1) {
    const y = plotTop + (i / 4) * plotHeight;
    svg.appendChild(svgElement("line", { x1: plotLeft, y1: y, x2: plotRight, y2: y, stroke: "#22303d", "stroke-width": 1 }));
  }

  svg.appendChild(svgElement("line", { x1: plotLeft, y1: plotBottom, x2: plotRight, y2: plotBottom, stroke: "#425363", "stroke-width": 1 }));
  svg.appendChild(svgElement("line", { x1: plotLeft, y1: plotTop, x2: plotLeft, y2: plotBottom, stroke: "#425363", "stroke-width": 1 }));

  [xMin, (xMin + xMax) / 2, xMax].forEach((value) => {
    const x = xScale(value);
    svg.appendChild(svgElement("text", {
      x,
      y: height - 8,
      "text-anchor": "middle",
      fill: "#97a5b3",
      "font-size": 11,
    }));
    svg.lastChild.textContent = formatNumber(value, 2);
  });

  seriesList.forEach((series) => {
    const points = series.points.map((point) => `${xScale(point.x)},${yScale(point.y)}`).join(" ");
    svg.appendChild(svgElement("polyline", {
      points,
      fill: "none",
      stroke: series.color,
      "stroke-width": series.width || 2.2,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    }));
  });
}

function renderDistributionPreview(editorKey) {
  const spec = getDistributionSpec(editorKey);
  const [xMin, xMax] = previewRange(spec, editorKey);
  const buyProbability = getNumber("buy_probability") || 0.5;
  const sampleCount = 72;
  const points = Array.from({ length: sampleCount }, (_, index) => {
    const ratio = sampleCount === 1 ? 0 : index / (sampleCount - 1);
    return xMin + (xMax - xMin) * ratio;
  });
  const summary = document.getElementById(getDistributionEditor(editorKey).summaryId);

  if (editorKey === "orderSize") {
    renderPreviewChart(
      getDistributionEditor(editorKey).previewId,
      [{
        color: "#79a7ff",
        points: points.map((x) => ({ x, y: densityAt(spec, x, "buy", buyProbability) })),
      }],
      xMin,
      xMax,
    );
    summary.textContent = `${spec.uiKind} | range ${formatNumber(xMin, 0)} to ${formatNumber(xMax, 0)}`;
    return;
  }

  const buyShape = effectiveDistributionShape(spec.uiKind, spec.params, "buy", buyProbability);
  const sellShape = effectiveDistributionShape(spec.uiKind, spec.params, "sell", buyProbability);
  renderPreviewChart(
    getDistributionEditor(editorKey).previewId,
    [
      {
        color: "#79a7ff",
        points: points.map((x) => ({ x, y: densityAt(spec, x, "buy", buyProbability) })),
      },
      {
        color: "#f4a259",
        points: points.map((x) => ({ x, y: densityAt(spec, x, "sell", buyProbability) })),
      },
    ],
    xMin,
    xMax,
  );
  if (buyShape === null || sellShape === null) {
    summary.textContent = `uniform | buy probability ${formatNumber(buyProbability, 2)} produces identical buy/sell offset curves`;
  } else {
    summary.textContent = `${spec.uiKind} | buy probability ${formatNumber(buyProbability, 2)} | buy shape ${formatNumber(buyShape, 2)} | sell shape ${formatNumber(sellShape, 2)}`;
  }
}

function getEventModelSpec() {
  return buildEventModelFromForm();
}

function eventEquationResponse(relativeErrorPct, ageTicks, model) {
  const relativeError = relativeErrorPct / 100;
  const window = Math.max(0, Number(model.no_effect_window_pct || 0) / 100);
  const adjustedError = Math.max(0, Math.abs(relativeError) - window);
  if (adjustedError <= 0) return 0;

  const squaredError = adjustedError * adjustedError;
  const decayFactor = 1 / Math.max(
    1,
    1 + Number(model.time_decay_coefficient || 0) * Math.pow(Math.max(0, ageTicks), Number(model.time_decay_exponent || 0)),
  );
  const rawMagnitude = Number(model.intercept || 0)
    + Number(model.squared_error_coefficient || 0) * Math.pow(squaredError, Number(model.squared_error_exponent || 0));
  const normalized = 1 - Math.exp(-Math.max(0, rawMagnitude) * decayFactor);
  return relativeError > 0 ? normalized : -normalized;
}

function renderCenteredPreviewChart(svgId, seriesList, xMin, xMax, yMin, yMax) {
  const svg = document.getElementById(svgId);
  clearSvg(svg);

  const width = Number(svg.getAttribute("viewBox").split(" ")[2]);
  const height = Number(svg.getAttribute("viewBox").split(" ")[3]);
  const margins = { top: 16, right: 16, bottom: 28, left: 42 };
  const plotLeft = margins.left;
  const plotRight = width - margins.right;
  const plotTop = margins.top;
  const plotBottom = height - margins.bottom;
  const xScale = makeScale(xMin, xMax, plotLeft, plotRight);
  const yScale = makeScale(yMin, yMax, plotBottom, plotTop);

  [yMin, (yMin + yMax) / 2, yMax].forEach((value) => {
    const y = yScale(value);
    svg.appendChild(svgElement("line", { x1: plotLeft, y1: y, x2: plotRight, y2: y, stroke: "#22303d", "stroke-width": 1 }));
  });

  svg.appendChild(svgElement("line", { x1: plotLeft, y1: yScale(0), x2: plotRight, y2: yScale(0), stroke: "#425363", "stroke-width": 1.1 }));
  svg.appendChild(svgElement("line", { x1: plotLeft, y1: plotTop, x2: plotLeft, y2: plotBottom, stroke: "#425363", "stroke-width": 1.1 }));

  [xMin, 0, xMax].forEach((value) => {
    const label = svgElement("text", {
      x: xScale(value),
      y: height - 8,
      "text-anchor": "middle",
      fill: "#97a5b3",
      "font-size": 11,
    });
    label.textContent = `${formatNumber(value, 1)}%`;
    svg.appendChild(label);
  });

  [-1, 0, 1].forEach((value) => {
    const label = svgElement("text", {
      x: plotLeft - 8,
      y: yScale(value) + 4,
      "text-anchor": "end",
      fill: "#97a5b3",
      "font-size": 11,
    });
    label.textContent = formatNumber(value, 2);
    svg.appendChild(label);
  });

  seriesList.forEach((series) => {
    const points = series.points.map((point) => `${xScale(point.x)},${yScale(point.y)}`).join(" ");
    svg.appendChild(svgElement("polyline", {
      points,
      fill: "none",
      stroke: series.color,
      "stroke-width": 2.2,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      "stroke-dasharray": series.dasharray || null,
    }));
  });
}

function renderEventEquationPreview() {
  const model = getEventModelSpec();
  const xMin = -12;
  const xMax = 12;
  const sampleCount = 101;
  const leadAge = Math.max(1, Number(model.periodic_expected_lead_mean || 1));
  const horizonAge = Math.max(leadAge + 1, Number(model.periodic_interval_mean || leadAge + 1));
  const xs = Array.from({ length: sampleCount }, (_, index) => xMin + ((xMax - xMin) * index) / (sampleCount - 1));

  renderCenteredPreviewChart(
    "event-equation-preview",
    [
      {
        color: "#79a7ff",
        points: xs.map((x) => ({ x, y: eventEquationResponse(x, 0, model) })),
      },
      {
        color: "#f4a259",
        dasharray: "6 4",
        points: xs.map((x) => ({ x, y: eventEquationResponse(x, leadAge, model) })),
      },
      {
        color: "#97a5b3",
        dasharray: "2 5",
        points: xs.map((x) => ({ x, y: eventEquationResponse(x, horizonAge, model) })),
      },
    ],
    xMin,
    xMax,
    -1,
    1,
  );

  document.getElementById("event-equation-summary").textContent = [
    `No-effect window ${formatNumber(model.no_effect_window_pct, 2)}%`,
    `Decay ${formatNumber(model.time_decay_coefficient, 2)} / age^${formatNumber(model.time_decay_exponent, 2)}`,
    `Squared error ${formatNumber(model.squared_error_coefficient, 2)} * error^(2*${formatNumber(model.squared_error_exponent, 2)})`,
  ].join(" | ");
}

function setSelectOptions(id, options, selectedValue) {
  const select = document.getElementById(id);
  if (!select) return;
  const markup = options.map((option) => `
    <option value="${escapeHtml(option.value)}"${option.value === selectedValue ? " selected" : ""}>${escapeHtml(option.label)}</option>
  `).join("");
  if (select.innerHTML !== markup) {
    select.innerHTML = markup;
  }
  if (selectedValue !== undefined && selectedValue !== null) {
    select.value = selectedValue;
  }
}

function hierarchyNodes(state) {
  return state.hierarchy?.nodes || [];
}

function hierarchyNodeMap(state) {
  return new Map(hierarchyNodes(state).map((node) => [node.id, node]));
}

function primaryAssetId(state) {
  return state.hierarchy?.primary_asset_id || state.hierarchy?.primaryAssetId || null;
}

function nodeLabel(node) {
  if (!node) return "--";
  if (node.type === "asset") {
    return `${node.metadata?.asset_id || node.metadata?.symbol || node.id} | ${node.name}`;
  }
  return `${node.type} | ${node.name}`;
}

function nodeRows(state) {
  return [
    ...(state.hierarchy_health?.markets || []),
    ...(state.hierarchy_health?.sectors || []),
    ...(state.hierarchy_health?.industries || []),
    ...(state.hierarchy_health?.assets || []),
  ];
}

function nodeHealthById(state, nodeId) {
  return nodeRows(state).find((row) => row.node_id === nodeId) || null;
}

function nodeModifierById(state, nodeId) {
  return (state.modifier_state?.node_modifiers_by_id || {})[nodeId]
    || (state.modifier_state?.asset_modifiers_by_id || {})[nodeId]
    || null;
}

function assetMembership(state) {
  return state.hierarchy?.asset_membership || {};
}

function descendantAssetIds(state, nodeId) {
  const node = hierarchyNodeMap(state).get(nodeId);
  if (!node) return [];
  if (node.type === "asset") return [node.id];
  const membership = assetMembership(state);
  return Object.entries(membership)
    .filter(([assetId, row]) => {
      if (!row) return false;
      if (node.type === "market") return row.market_id === nodeId;
      if (node.type === "sector") return row.sector_id === nodeId;
      if (node.type === "industry") return row.industry_id === nodeId;
      return assetId === nodeId;
    })
    .map(([assetId]) => assetId);
}

function nodeScopeOptions(state) {
  return ["market", "sector", "industry", "asset"]
    .filter((type) => hierarchyNodes(state).some((node) => node.type === type))
    .map((type) => ({ value: type, label: type[0].toUpperCase() + type.slice(1) }));
}

function defaultInspectionNodeId(state, scope) {
  const nodes = hierarchyNodes(state).filter((node) => node.type === scope);
  if (!nodes.length) {
    return primaryAssetId(state);
  }
  if (scope === "asset") {
    return nodes.some((node) => node.id === primaryAssetId(state))
      ? primaryAssetId(state)
      : nodes[0].id;
  }
  return nodes[0].id;
}

function preferredDescendantAssetId(state, nodeId, preferredAssetId = null) {
  const assetIds = descendantAssetIds(state, nodeId);
  if (!assetIds.length) {
    return primaryAssetId(state);
  }
  if (preferredAssetId && assetIds.includes(preferredAssetId)) {
    return preferredAssetId;
  }
  const primary = primaryAssetId(state);
  if (primary && assetIds.includes(primary)) {
    return primary;
  }
  return assetIds[0];
}

function ensureInspectionView(state) {
  const nodes = hierarchyNodes(state);
  if (!nodes.length) return;

  const scopeOptions = nodeScopeOptions(state);
  const validScopes = scopeOptions.map((option) => option.value);
  if (!validScopes.includes(stateStore.inspection.scope)) {
    stateStore.inspection.scope = validScopes.includes("asset") ? "asset" : validScopes[0];
  }

  const scopedNodes = nodes.filter((node) => node.type === stateStore.inspection.scope);
  if (!scopedNodes.some((node) => node.id === stateStore.inspection.nodeId)) {
    stateStore.inspection.nodeId = defaultInspectionNodeId(state, stateStore.inspection.scope);
  }

  setSelectOptions("view-scope-select", scopeOptions, stateStore.inspection.scope);
  setSelectOptions(
    "view-target-select",
    scopedNodes.map((node) => ({ value: node.id, label: nodeLabel(node) })),
    stateStore.inspection.nodeId,
  );
}

function selectedInspectionNode(state) {
  const nodeId = stateStore.inspection.nodeId || primaryAssetId(state);
  return hierarchyNodeMap(state).get(nodeId) || null;
}

function selectedInspectionNodeId(state) {
  return selectedInspectionNode(state)?.id || null;
}

function selectedInspectionAssetId(state) {
  const node = selectedInspectionNode(state);
  return node?.type === "asset" ? node.id : null;
}

function analyticsFocusAssetId(state) {
  const inspectionAssetId = selectedInspectionAssetId(state);
  if (inspectionAssetId) {
    return inspectionAssetId;
  }
  const inspectionNodeId = selectedInspectionNodeId(state);
  return preferredDescendantAssetId(state, inspectionNodeId, primaryAssetId(state));
}

function parseNumberList(value, cast = Number, fallback = []) {
  const parsed = String(value || "")
    .split(",")
    .map((token) => token.trim())
    .filter(Boolean)
    .map((token) => cast(token))
    .filter((token) => Number.isFinite(token));
  return parsed.length ? parsed : fallback.slice();
}

function getOptionsAnalyticsControls() {
  return {
    model: document.getElementById("options-model-select").value,
    smileMetric: document.getElementById("options-smile-metric-select").value,
    smileMaturityTicks: Number(document.getElementById("options-smile-maturity-select").value || 0),
    maturities: parseNumberList(document.getElementById("options-maturities-input").value, Number, [5, 10, 21, 42, 63, 126]),
    strikes: parseNumberList(document.getElementById("options-strikes-input").value, Number, [0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.2]),
  };
}

function getShortInterestControls() {
  return {
    lookback: Number(document.getElementById("short-lookback-input").value || 180),
    volume_lookback: Number(document.getElementById("short-volume-lookback-input").value || 20),
    base_pct: Number(document.getElementById("short-base-pct-input").value || 8),
    max_pct: Number(document.getElementById("short-max-pct-input").value || 55),
    float_shares: Number(document.getElementById("short-float-shares-input").value || 1000000),
    ticks_per_day: Number(document.getElementById("short-ticks-per-day-input").value || 20),
  };
}

function getPrvControls() {
  return {
    comparison_model: document.getElementById("prv-model-select").value,
    lookback: Number(document.getElementById("prv-lookback-input").value || 60),
    vol_window: Number(document.getElementById("prv-vol-window-input").value || 30),
    ticks_per_day: Number(document.getElementById("prv-ticks-per-day-input").value || 20),
    maturities: parseNumberList(document.getElementById("prv-maturities-input").value, Number, [5, 10, 21, 42, 63, 126]),
    reversion_ticks: Number(document.getElementById("prv-reversion-ticks-input").value || 42),
  };
}

function getRatesControls() {
  return {
    base_rate: Number(document.getElementById("rates-base-rate-input").value || 0.04),
    dividend_yield: Number(document.getElementById("rates-dividend-yield-input").value || 0.015),
    borrow_base_spread: Number(document.getElementById("rates-borrow-base-spread-input").value || 0.02),
    borrow_stress_weight: Number(document.getElementById("rates-borrow-stress-weight-input").value || 0.08),
    borrow_crowding_weight: Number(document.getElementById("rates-borrow-crowding-weight-input").value || 0.06),
    term_slope: Number(document.getElementById("rates-term-slope-input").value || 0.01),
  };
}

function analyticsRequestShape(state) {
  const assetId = analyticsFocusAssetId(state);
  const options = getOptionsAnalyticsControls();
  const shortInterest = getShortInterestControls();
  const prv = getPrvControls();
  const rates = getRatesControls();
  const requestShape = {
    sessionId: state.session_id ?? 0,
    assetId,
    options,
    shortInterest,
    prv,
    rates,
  };
  return {
    assetId,
    options,
    shortInterest,
    prv,
    rates,
    requestKey: JSON.stringify({
      sessionId: requestShape.sessionId,
      assetId: requestShape.assetId,
      options: {
        model: options.model,
        maturities: options.maturities,
        strikes: options.strikes,
      },
      shortInterest,
      prv,
      rates,
    }),
  };
}

function syncValidationSelectionFromInspection(state) {
  const node = selectedInspectionNode(state);
  if (!node) return;
  stateStore.validation.selectedNodeId = node.id;
  stateStore.validation.selectedAssetId = node.type === "asset"
    ? node.id
    : preferredDescendantAssetId(state, node.id, stateStore.validation.selectedAssetId);
}

function syncInspectionSelectionFromValidation(state) {
  const nodeMap = hierarchyNodeMap(state);
  const validationNode = stateStore.validation.selectedNodeId
    ? nodeMap.get(stateStore.validation.selectedNodeId)
    : null;

  if (validationNode) {
    stateStore.inspection.scope = validationNode.type;
    stateStore.inspection.nodeId = validationNode.id;
    return;
  }

  const validationAsset = stateStore.validation.selectedAssetId
    ? nodeMap.get(stateStore.validation.selectedAssetId)
    : null;
  if (validationAsset) {
    stateStore.inspection.scope = validationAsset.type;
    stateStore.inspection.nodeId = validationAsset.id;
  }
}

function chartFocusAssetId(state) {
  const assetIds = state.hierarchy?.asset_ids || state.hierarchy?.assetIds || [];
  if (assetIds.includes(stateStore.validation.selectedAssetId)) {
    return stateStore.validation.selectedAssetId;
  }
  const focusNodeId = chartFocusNodeId(state);
  if (focusNodeId) {
    return preferredDescendantAssetId(state, focusNodeId, null);
  }
  const inspectionAssetId = selectedInspectionAssetId(state);
  if (inspectionAssetId) return inspectionAssetId;
  const inspectionNodeId = selectedInspectionNodeId(state);
  return preferredDescendantAssetId(state, inspectionNodeId, null);
}

function chartFocusNodeId(state) {
  const nodeIds = new Set(hierarchyNodes(state).map((node) => node.id));
  if (nodeIds.has(stateStore.validation.selectedNodeId)) {
    return stateStore.validation.selectedNodeId;
  }
  const inspectionNodeId = selectedInspectionNodeId(state);
  if (inspectionNodeId && nodeIds.has(inspectionNodeId)) {
    return inspectionNodeId;
  }
  if (nodeIds.has(stateStore.validation.selectedAssetId)) {
    return stateStore.validation.selectedAssetId;
  }
  return primaryAssetId(state);
}

function inspectionParticipantState(state) {
  const assetId = selectedInspectionAssetId(state);
  if (!assetId) return null;
  return state.participant_state_by_asset?.[assetId]
    || (assetId === primaryAssetId(state) ? state.participant_state : null)
    || null;
}

function inspectionBookView(state) {
  const assetId = selectedInspectionAssetId(state);
  if (!assetId) return null;
  return state.books_by_asset?.[assetId]
    || (assetId === primaryAssetId(state)
      ? {
          asset: state.snapshot?.asset,
          quote: state.snapshot?.quote,
          book: state.book,
          statistics: state.snapshot?.statistics,
          last_price: state.snapshot?.last_price,
        }
      : null)
    || null;
}

function inspectionRows(state, groupedKey, flatKey) {
  const node = selectedInspectionNode(state);
  if (!node) return [];
  if (node.type === "asset") {
    return state[groupedKey]?.[node.id] || [];
  }
  const assetIds = new Set(descendantAssetIds(state, node.id));
  return (state[flatKey] || []).filter((row) => assetIds.has(row.node_id));
}

function inspectionOrderSessions(state) {
  const assetId = selectedInspectionAssetId(state);
  if (!assetId) return [];
  return state.order_sessions_by_asset?.[assetId] || [];
}

function inspectionLiveOrderMap(state) {
  const liveOrders = new Map();
  if (selectedInspectionNode(state)?.type !== "asset") {
    return liveOrders;
  }
  const book = inspectionBookView(state)?.book;
  if (!book) {
    return liveOrders;
  }

  const addLevels = (levels) => {
    (levels || []).forEach((level) => {
      (level.orders || []).forEach((order) => {
        liveOrders.set(order.order_id, order);
      });
    });
  };

  addLevels(book.bid_levels);
  addLevels(book.ask_levels);
  return liveOrders;
}

function inspectionOrderLifecycle(state) {
  const fillTotals = new Map();
  const accumulateFill = (orderId, fill) => {
    if (!orderId) return;
    const existing = fillTotals.get(orderId) || { filledQuantity: 0, lastTick: null };
    existing.filledQuantity += Number(fill.quantity || 0);
    existing.lastTick = Math.max(existing.lastTick ?? 0, Number(fill.tick || 0));
    fillTotals.set(orderId, existing);
  };

  inspectionRows(state, "recent_fills_by_asset", "recent_fills").forEach((fill) => {
    accumulateFill(fill.buy_order_id, fill);
    accumulateFill(fill.sell_order_id, fill);
  });

  return {
    liveOrders: inspectionLiveOrderMap(state),
    fillTotals,
    cancelledOrderIds: new Set(
      inspectionRows(state, "recent_cancellations_by_asset", "recent_cancellations")
        .map((row) => row.order_id)
        .filter(Boolean)
    ),
    rejectedOrderIds: new Set(
      inspectionRows(state, "recent_rejections_by_asset", "recent_rejections")
        .map((row) => row.order_id)
        .filter(Boolean)
    ),
  };
}

function resolveRecentOrderStatus(order, lifecycle) {
  const liveOrder = lifecycle.liveOrders.get(order.order_id) || null;
  const fillStats = lifecycle.fillTotals.get(order.order_id) || null;
  const filledQuantity = Math.max(
    Number(fillStats?.filledQuantity || 0),
    Number(liveOrder?.filled_quantity || 0),
    0
  );
  const submittedQuantity = Math.max(0, Number(order.quantity || 0));

  if (liveOrder) {
    return {
      key: filledQuantity > 0 ? "partial_resting" : "resting",
      label: filledQuantity > 0 ? "Partial resting" : "Resting",
    };
  }
  if (lifecycle.cancelledOrderIds.has(order.order_id)) {
    return {
      key: filledQuantity > 0 ? "partial_cancelled" : "cancelled",
      label: filledQuantity > 0 ? "Partial / cancelled" : "Cancelled",
    };
  }
  if (lifecycle.rejectedOrderIds.has(order.order_id)) {
    return {
      key: filledQuantity > 0 ? "partial_rejected" : "rejected",
      label: filledQuantity > 0 ? "Partial / rejected" : "Rejected",
    };
  }
  if (submittedQuantity > 0 && filledQuantity >= submittedQuantity) {
    return { key: "filled", label: "Filled" };
  }
  if (filledQuantity > 0) {
    return { key: "partial_fill", label: "Partial fill" };
  }
  return { key: "submitted", label: "Submitted" };
}

function ensureValidationFocus(state) {
  const nodes = state.hierarchy?.nodes || [];
  const assetIds = state.hierarchy?.asset_ids || state.hierarchy?.assetIds || nodes.filter((node) => node.type === "asset").map((node) => node.id);
  const nodeIds = nodes.map((node) => node.id);
  const scenario = scenarioFromRunContext() || getSelectedScenario();

  if (!assetIds.includes(stateStore.validation.selectedAssetId)) {
    stateStore.validation.selectedAssetId = scenario?.focusAssetId && assetIds.includes(scenario.focusAssetId)
      ? scenario.focusAssetId
      : (assetIds[0] || null);
  }
  if (!nodeIds.includes(stateStore.validation.selectedNodeId)) {
    stateStore.validation.selectedNodeId = scenario?.focusNodeId && nodeIds.includes(scenario.focusNodeId)
      ? scenario.focusNodeId
      : (stateStore.validation.selectedAssetId || nodeIds[0] || null);
  }

  setSelectOptions(
    "focus-asset-select",
    assetIds.map((assetId) => {
      const node = nodes.find((candidate) => candidate.id === assetId);
      return {
        value: assetId,
        label: `${node?.metadata?.asset_id || node?.metadata?.symbol || assetId} • ${node?.name || assetId}`,
      };
    }),
    stateStore.validation.selectedAssetId,
  );
  setSelectOptions(
    "focus-node-select",
    nodes.map((node) => ({ value: node.id, label: `${node.type} • ${node.name}` })),
    stateStore.validation.selectedNodeId,
  );
}

function selectedAssetModifier(state) {
  const assetId = stateStore.validation.selectedAssetId || state.hierarchy?.primary_asset_id || state.hierarchy?.primaryAssetId;
  return (state.modifier_state?.asset_modifiers_by_id || {})[assetId] || null;
}

function selectedNodeHealth(state) {
  const rows = [
    ...(state.hierarchy_health?.markets || []),
    ...(state.hierarchy_health?.sectors || []),
    ...(state.hierarchy_health?.industries || []),
    ...(state.hierarchy_health?.assets || []),
  ];
  return rows.find((row) => row.node_id === stateStore.validation.selectedNodeId) || null;
}

function renderValidationLab(state) {
  const scenarios = Object.values(getValidationScenarioMap());
  const selectedScenario = getSelectedScenario();
  setSelectOptions(
    "scenario-select",
    scenarios.map((scenario) => ({ value: scenario.id, label: scenario.title })),
    selectedScenario.id,
  );
  ensureValidationFocus(state);

  const activeScenario = scenarioFromRunContext();
  const assertions = evaluateScenarioAssertions(state, activeScenario);
  const summary = document.getElementById("validation-summary-text");
  const description = document.getElementById("scenario-description");
  const body = document.getElementById("validation-assertions-table");

  summary.textContent = [
    activeScenario ? `Loaded ${activeScenario.title}` : "Scenario not yet loaded",
    `Focus asset ${stateStore.validation.selectedAssetId || "--"}`,
    `Focus node ${stateStore.validation.selectedNodeId || "--"}`,
    activeScenario && stateStore.validation.lastRunTick !== null ? `Last run through tick ${stateStore.validation.lastRunTick}` : "No scenario window run yet",
  ].join(" | ");
  description.textContent = selectedScenario.description;

  if (!assertions.length) {
    body.innerHTML = '<tr><td colspan="3">Load and run a validation preset to populate scenario checks.</td></tr>';
  } else {
    body.innerHTML = assertions.map((row) => `
      <tr>
        <td>${escapeHtml(row.label)}</td>
        <td>${row.passed ? "PASS" : "CHECK"}</td>
        <td>${escapeHtml(row.detail)}</td>
      </tr>
    `).join("");
  }

  const isRunning = Boolean(state.runtime?.is_running);
  document.getElementById("load-scenario-btn").disabled = isRunning;
  document.getElementById("run-scenario-btn").disabled = isRunning;
  document.getElementById("step-scenario-btn").disabled = isRunning;
}

function renderHealthTable(bodyId, rows, emptyText) {
  const body = document.getElementById(bodyId);
  if (!rows?.length) {
    body.innerHTML = `<tr><td colspan="5">${escapeHtml(emptyText)}</td></tr>`;
    return;
  }

  body.innerHTML = rows.map((row) => `
    <tr>
      <td>${escapeHtml(row.node_name || row.display_name || row.node_id)}</td>
      <td>${formatNumber(row.current_value, 2)}</td>
      <td>${formatSignedNumber((row.current_return || 0) * 100, 2)}%</td>
      <td>${formatSignedNumber(row.modifier?.propagated_event_term, 3)}</td>
      <td>${formatSignedNumber(row.modifier?.return_feedback_term, 3)}</td>
    </tr>
  `).join("");
}

function renderHierarchyHealth(state) {
  const health = state.hierarchy_health || {};
  document.getElementById("hierarchy-health-summary").textContent = [
    `Signals ${health.active_signal_count || 0}`,
    `Transient ${health.active_transient_event_count || 0}`,
    `Persistent ${health.active_persistent_event_count || 0}`,
    `Scheduled ${health.scheduled_event_count || 0}`,
  ].join(" | ");

  renderHealthTable("market-health-table", health.markets || [], "No market nodes.");
  renderHealthTable("sector-health-table", health.sectors || [], "No sector nodes.");
  renderHealthTable("industry-health-table", health.industries || [], "No industry nodes.");
  renderHealthTable("asset-health-table", health.assets || [], "No asset nodes.");
}

function renderSummary(state) {
  const node = selectedInspectionNode(state);
  const nodeId = node?.id || primaryAssetId(state);
  const nodeHealth = nodeHealthById(state, nodeId) || {};
  const nodeModifier = nodeModifierById(state, nodeId) || {};
  const distribution = nodeModifier.distribution || {};
  const participantState = inspectionParticipantState(state);
  const bookView = inspectionBookView(state);
  const quote = bookView?.quote || {};
  const snapshot = state.snapshot || {};
  const eventState = state.event_state || snapshot.event_state || {};
  const selectedNodeEventState = (eventState.node_event_states || {})[nodeId] || {};
  const runtime = state.runtime || {};
  const tickLimit = state.config?.n_ticks ?? runtime.tick_limit ?? 0;
  const stats = bookView?.statistics || {};
  const eventBias = Number(nodeModifier.net_bias ?? nodeHealth.modifier?.net_bias ?? selectedNodeEventState.net_bias ?? 0);
  const flowSkew = Number(distribution.buy_probability_shift ?? 0);
  const currentValue = selectedNodeEventState.current_value ?? nodeHealth.current_value ?? null;
  const lastValue = node?.type === "asset"
    ? (bookView?.last_price ?? nodeHealth.current_value ?? snapshot.last_price)
    : nodeHealth.current_value;

  document.getElementById("view-target-value").textContent = nodeLabel(node);
  document.getElementById("tick-value").textContent = state.tick;
  document.getElementById("last-price-value").textContent = formatNumber(lastValue, 2);
  document.getElementById("mid-value").textContent = formatNumber(quote.midprice, 2);
  document.getElementById("spread-value").textContent = formatNumber(quote.spread, 2);
  document.getElementById("top-current-value").textContent = formatNumber(currentValue, 2);
  document.getElementById("top-flow-skew-value").textContent = formatSignedNumber(flowSkew, 3);
  document.getElementById("top-depth-skew-value").textContent = formatSignedNumber(eventBias, 3);
  document.getElementById("runtime-value").textContent = runtime.is_running
    ? `${formatNumber(runtime.ticks_per_second, 1)} tps`
    : "Paused";
  document.getElementById("tick-limit-value").textContent = formatTickLimit(tickLimit);
  document.getElementById("held-shares-value").textContent = participantState ? String(participantState.held_shares ?? 0) : "--";
  document.getElementById("outstanding-orders-value").textContent = participantState
    ? String(participantState.outstanding_order_count ?? 0)
    : "--";

  const summaryBits = node?.type === "asset"
    ? [
        `Recent return ${formatNumber((stats.recent_return || 0) * 100, 2)}%`,
        `Realized vol ${formatNumber((stats.realized_volatility || 0) * 100, 2)}%`,
        `Avg volume ${formatNumber(stats.average_volume || 0, 1)}`,
        `Trades ${formatNumber(nodeHealth.trade_count || 0, 0)}`,
        `Cached ticks ${state.history?.length || 0}`,
      ]
    : [
        `Current return ${formatNumber((nodeHealth.current_return || 0) * 100, 2)}%`,
        `Lagged return ${formatNumber((nodeHealth.lagged_return || 0) * 100, 2)}%`,
        `Volume ${formatNumber(nodeHealth.volume || 0, 0)}`,
        `Trades ${formatNumber(nodeHealth.trade_count || 0, 0)}`,
        `Assets ${descendantAssetIds(state, nodeId).length}`,
        `Cached ticks ${state.history?.length || 0}`,
      ];
  document.getElementById("price-stats").textContent = summaryBits.join(" | ");

  document.getElementById("consistency-box").textContent = JSON.stringify(state.consistency || {}, null, 2);
}

function renderHierarchy(state) {
  const container = document.getElementById("hierarchy-tree");
  const summary = document.getElementById("hierarchy-summary");
  const hierarchy = state.hierarchy || {};
  const nodes = hierarchy.nodes || [];

  if (!nodes.length) {
    summary.textContent = "No hierarchy nodes are available.";
    container.innerHTML = '<p class="muted">No hierarchy nodes are available.</p>';
    return;
  }

  const nodeMap = new Map(nodes.map((node) => [node.id, node]));
  const rootIds = hierarchy.root_ids || hierarchy.rootIds || nodes.filter((node) => !node.parent_id && !node.parentId).map((node) => node.id);
  const assetIds = hierarchy.asset_ids || hierarchy.assetIds || nodes.filter((node) => node.type === "asset").map((node) => node.id);
  const primaryAssetId = hierarchy.primary_asset_id || hierarchy.primaryAssetId || "--";
  const selectedViewNodeId = selectedInspectionNodeId(state);
  const selectedChartAssetId = chartFocusAssetId(state);
  const highlightedPathIds = new Set();

  const registerPath = (startId) => {
    let current = startId ? nodeMap.get(startId) : null;
    while (current) {
      highlightedPathIds.add(current.id);
      current = current.parent_id ? nodeMap.get(current.parent_id) : null;
    }
  };
  registerPath(selectedViewNodeId);
  registerPath(selectedChartAssetId);

  summary.textContent = [
    `Roots ${rootIds.length}`,
    `Nodes ${nodes.length}`,
    `Assets ${assetIds.length}`,
    `Primary ${primaryAssetId}`,
    selectedChartAssetId ? `Active ${nodeMap.get(selectedChartAssetId)?.metadata?.asset_id || selectedChartAssetId}` : null,
    selectedViewNodeId ? `View ${nodeMap.get(selectedViewNodeId)?.name || selectedViewNodeId}` : null,
  ].filter(Boolean).join(" | ");

  const renderNode = (nodeId) => {
    const node = nodeMap.get(nodeId);
    if (!node) return "";

    const simulationState = node.simulation_state || {};
    const modifierSummary = simulationState.active_modifier_summary || {};
    const childIds = node.childIds || node.child_ids || [];
    const metrics = [
      `Value ${formatNumber(simulationState.current_value, 2)}`,
      `Return ${formatSignedNumber((simulationState.current_return || 0) * 100, 2)}%`,
      `Lag ${formatSignedNumber((simulationState.lagged_return || 0) * 100, 2)}%`,
      `Event ${formatSignedNumber(modifierSummary.propagated_event_term || 0, 3)}`,
      `Feedback ${formatSignedNumber(modifierSummary.return_feedback_term || 0, 3)}`,
    ];

    if (
      Number(modifierSummary.active_transient_count || 0)
      || Number(modifierSummary.active_persistent_count || 0)
      || Number(modifierSummary.scheduled_count || 0)
    ) {
      metrics.push(
        `Events T${modifierSummary.active_transient_count || 0} / P${modifierSummary.active_persistent_count || 0} / S${modifierSummary.scheduled_count || 0}`,
      );
    }
    if (modifierSummary.net_bias !== undefined) {
      metrics.push(`Bias ${formatSignedNumber(modifierSummary.net_bias || 0, 3)}`);
    }

    if (node.type === "asset" && node.membership) {
      metrics.push(`Industry ${node.membership.industry_id}`);
    }

    const isViewNode = node.id === selectedViewNodeId;
    const isChartAsset = node.id === selectedChartAssetId;
    const itemClassNames = [
      "hierarchy-item",
      highlightedPathIds.has(node.id) ? "hierarchy-item-context" : "",
      (isViewNode || isChartAsset) ? "hierarchy-item-selected" : "",
    ].filter(Boolean).join(" ");

    return `
      <li>
        <div class="${itemClassNames}">
          <div class="hierarchy-node-top">
            <span class="hierarchy-node-type">${escapeHtml(node.type)}</span>
            <span class="hierarchy-node-name">${escapeHtml(node.name)}</span>
            ${isViewNode ? '<span class="hierarchy-node-selection">view</span>' : ""}
            ${isChartAsset ? '<span class="hierarchy-node-selection secondary">active</span>' : ""}
            ${node.is_primary_asset ? '<span class="hierarchy-node-primary">primary</span>' : ""}
            <span class="hierarchy-node-id">${escapeHtml(node.id)}</span>
          </div>
          <div class="hierarchy-node-metrics">${metrics.map((metric) => `<span>${escapeHtml(metric)}</span>`).join("")}</div>
        </div>
        ${childIds.length ? `<ul>${childIds.map((childId) => renderNode(childId)).join("")}</ul>` : ""}
      </li>
    `;
  };

  container.innerHTML = `<ul class="hierarchy-tree">${rootIds.map((rootId) => renderNode(rootId)).join("")}</ul>`;
}

function formatTickValue(value) {
  return value === null || value === undefined ? "--" : String(value);
}

function minimumDefined(values) {
  const filtered = values.filter((value) => value !== null && value !== undefined);
  return filtered.length ? Math.min(...filtered) : null;
}

function renderEventState(state) {
  const eventState = state.event_state || state.snapshot?.event_state || {};
  const selectedNode = selectedInspectionNode(state);
  const selectedNodeId = selectedNode?.id || eventState.primary_node_id || state.hierarchy?.primary_asset_id;
  const nodeEventStates = eventState.node_event_states || {};
  const selectedNodeState = nodeEventStates[selectedNodeId] || {};
  const signals = selectedNodeState.signals || [];
  const recentEvents = eventState.recent_events || [];
  const activeEvents = [
    ...(selectedNodeState.active_transient_events || []),
    ...(selectedNodeState.active_lead_in_events || []),
  ];
  const scheduledUpcoming = selectedNodeState.upcoming_scheduled_events || [];
  const activePersistent = selectedNodeState.active_persistent_events || [];
  const persistentControls = eventState.persistent_controls || [];
  const recentNodeEvents = recentEvents.filter((row) => row.node_id === selectedNodeId);

  document.getElementById("current-value-value").textContent = formatNumber(selectedNodeState.current_value, 2);
  document.getElementById("expected-current-value").textContent = selectedNodeState.expected_value === null || selectedNodeState.expected_value === undefined
    ? "--"
    : formatNumber(selectedNodeState.expected_value, 2);
  document.getElementById("event-bias-value").textContent = formatNumber(selectedNodeState.net_bias, 3);
  document.getElementById("next-expected-post-value").textContent = formatTickValue(
    minimumDefined(scheduledUpcoming.map((row) => row.lead_in_tick)),
  );
  document.getElementById("next-periodic-value").textContent = formatTickValue(
    minimumDefined(scheduledUpcoming.map((row) => row.release_tick)),
  );
  document.getElementById("active-signal-count-value").textContent = String(signals.length);

  const currentSignal = signals.find((signal) => signal.signal_kind === "current_value");
  const expectedSignal = signals.find((signal) => signal.signal_kind === "expected_current_value");
  document.getElementById("event-summary-text").textContent = [
    `View ${nodeLabel(selectedNode)}`,
    `Primary ${eventState.primary_node_id || "asset.mock"}`,
    `Source ${selectedNodeState.current_value_source || "initial"} @ tick ${formatTickValue(selectedNodeState.current_value_tick)}`,
    currentSignal ? `CV error ${formatNumber(currentSignal.relative_error_pct, 2)}%` : null,
    expectedSignal ? `ECV error ${formatNumber(expectedSignal.relative_error_pct, 2)}%` : "No active lead-in expectation",
    `Node events ${activeEvents.length}`,
    `Scheduled ${scheduledUpcoming.length}`,
    `Persistent ${activePersistent.length}`,
    `Global controls ${persistentControls.length}`,
  ].filter(Boolean).join(" | ");

  const transientBody = document.getElementById("active-transient-table");
  if (!activeEvents.length) {
    transientBody.innerHTML = '<tr><td colspan="5">No active transient effects.</td></tr>';
  } else {
    transientBody.innerHTML = activeEvents.slice(0, 12).map((row) => `
      <tr>
        <td>${escapeHtml(row.origin_node_id)}</td>
        <td>${escapeHtml(row.phase || "--")}</td>
        <td>${escapeHtml(row.signal_kind || "--")}</td>
        <td>${formatNumber(row.fair_value, 2)}</td>
        <td>${formatSignedNumber(row.raw_effect?.signed_response, 3)}</td>
      </tr>
    `).join("");
  }

  const scheduledBody = document.getElementById("scheduled-upcoming-table");
  if (!scheduledUpcoming.length) {
    scheduledBody.innerHTML = '<tr><td colspan="7">No scheduled events queued.</td></tr>';
  } else {
    scheduledBody.innerHTML = scheduledUpcoming.slice(0, 12).map((row) => `
      <tr>
        <td>${escapeHtml(row.origin_node_id)}</td>
        <td>${escapeHtml(row.state || "--")}</td>
        <td>${formatTickValue(row.lead_in_tick)}</td>
        <td>${formatTickValue(row.release_tick)}</td>
        <td>${formatNumber(row.expected_value, 2)}</td>
        <td>${formatNumber(row.realized_value, 2)}</td>
        <td>${formatSignedNumber(row.surprise, 2)}</td>
      </tr>
    `).join("");
  }

  const persistentBody = document.getElementById("persistent-event-table");
  if (!activePersistent.length) {
    persistentBody.innerHTML = '<tr><td colspan="7">No persistent states are active.</td></tr>';
  } else {
    persistentBody.innerHTML = activePersistent.slice(0, 12).map((row) => `
      <tr>
        <td>${escapeHtml(row.origin_node_id)}</td>
        <td>${escapeHtml(row.persistent_key || "--")}</td>
        <td>${escapeHtml(row.status || "--")}</td>
        <td>${formatSignedNumber(row.current_contribution, 2)}</td>
        <td>${formatNumber(row.current_multiplier, 2)}</td>
        <td>${formatTickValue(row.unwind_remaining_ticks)}</td>
        <td>${formatSignedNumber(row.raw_effect?.signed_response, 3)}</td>
      </tr>
    `).join("");
  }

  const controlContainer = document.getElementById("persistent-controls");
  if (!persistentControls.length) {
    controlContainer.innerHTML = '<p class="muted">No persistent activation/deactivation definitions are configured.</p>';
  } else {
    controlContainer.innerHTML = persistentControls.map((row) => `
      <div class="persistent-control-row">
        <div>
          <strong>${escapeHtml(row.definition_name || row.definition_id)}</strong>
        </div>
        <div class="persistent-control-meta">
          <span>${escapeHtml(row.mode)}</span>
          <span>${escapeHtml(row.node_id)}</span>
          <span>Key ${escapeHtml(row.persistent_key || "--")}</span>
          <span>State ${escapeHtml(row.matching_state_status || "--")}</span>
          <span>Time ${row.time_eligible ? "ready" : "blocked"}</span>
          <span>Cond ${row.condition_eligible ? "ready" : "blocked"}</span>
        </div>
        <div class="persistent-control-actions">
          <button
            type="button"
            data-persistent-definition-id="${escapeHtml(row.definition_id)}"
            data-persistent-node-id="${escapeHtml(row.node_id)}"
            ${state.runtime?.is_running ? "disabled" : ""}
          >
            Trigger
          </button>
        </div>
      </div>
    `).join("");

    controlContainer.querySelectorAll("button[data-persistent-definition-id]").forEach((button) => {
      button.addEventListener("click", () => handleAction(() => triggerPersistentControl(
        button.dataset.persistentDefinitionId,
        button.dataset.persistentNodeId,
      )));
    });
  }

  const body = document.getElementById("event-log-table");
  if (!recentNodeEvents.length) {
    body.innerHTML = '<tr><td colspan="6">No event publications yet.</td></tr>';
    return;
  }

  body.innerHTML = recentNodeEvents.slice(-18).reverse().map((row) => `
    <tr>
      <td>${row.tick}</td>
      <td>${escapeHtml(row.node_id || "--")}</td>
      <td>${escapeHtml(row.event_type || "--")}</td>
      <td>${formatNumber(row.value, 2)}</td>
      <td>${formatNumber(row.delta, 2)}</td>
      <td>${formatTickValue(row.release_tick)}</td>
    </tr>
  `).join("");
}

function renderModifierDiagnostics(state) {
  const modifierState = state.modifier_state || {};
  const node = selectedInspectionNode(state);
  const nodeId = node?.id || null;
  const modifier = nodeId ? nodeModifierById(state, nodeId) : null;
  const focusedNode = nodeId ? nodeHealthById(state, nodeId) : null;
  const summarizeDistributionComponent = (component) => {
    const payload = component || {};
    return [
      `bias ${formatSignedNumber(payload.buy_probability_shift || 0, 3)}`,
      `offset ${formatSignedNumber(payload.price_offset_bias || 0, 3)}`,
      `mkt ${formatSignedNumber(payload.market_order_ratio_shift || 0, 3)}`,
      `act ${formatNumber(payload.action_probability_scale || 1, 2)}x`,
      `qty ${formatNumber(payload.quantity_scale || 1, 2)}x`,
    ].join(" | ");
  };

  document.getElementById("modifier-summary-text").textContent = [
    `View ${nodeLabel(node)}`,
    `Type ${node?.type || "--"}`,
    `Primary ${modifierState.primary_asset_modifier?.node_id || state.hierarchy?.primary_asset_id || "--"}`,
  ].join(" | ");

  const assetBody = document.getElementById("selected-modifier-breakdown");
  if (!modifier) {
    assetBody.innerHTML = '<tr><td colspan="3">No modifier state is available for the selected view.</td></tr>';
  } else {
    const distribution = modifier.distribution || {};
    const pipeline = modifier.distribution_pipeline || {};
    const micro = modifier.microstructure || focusedNode?.microstructure || {};
    const rows = [
      ["Transient event contribution", modifier.event_terms?.transient ?? focusedNode?.modifier?.transient_term, "Transient propagated response on the selected node"],
      ["Scheduled expectation contribution", modifier.event_terms?.expected ?? focusedNode?.modifier?.expected_term, "Lead-in expectation term"],
      ["Realized surprise contribution", modifier.event_terms?.surprise ?? focusedNode?.modifier?.surprise_term, "Post-release surprise term"],
      ["Persistent-state contribution", modifier.event_terms?.persistent ?? focusedNode?.modifier?.persistent_term, "Persistent propagated effect"],
      ["Parent-return feedback contribution", modifier.return_feedback_term ?? focusedNode?.modifier?.return_feedback_term, "Lagged ancestor returns only"],
      ["Final composed modifier", modifier.net_bias ?? focusedNode?.modifier?.net_bias, "Net modifier delivered downstream from this node"],
    ];
    if (node?.type === "asset") {
      rows.push(
        ["Buy-probability shift", distribution.buy_probability_shift, "Applied to side selection"],
        ["Market-order ratio shift", distribution.market_order_ratio_shift, "Optional aggressiveness tilt between market and resting flow"],
        ["Action-probability scale", `${formatNumber(distribution.action_probability_scale, 2)}x`, "Applied to action intensity"],
        ["Quantity scale", `${formatNumber(distribution.quantity_scale, 2)}x`, "Applied to order sizing"],
        ["Event distribution component", summarizeDistributionComponent(pipeline.event_component), "Event/fair-value stage only"],
        ["Momentum distribution component", summarizeDistributionComponent(pipeline.momentum_component), "Short/mid/long trend overlay"],
        ["Crowding distribution component", summarizeDistributionComponent(pipeline.crowding_component), "Crowding, stress, and holding-cost overlay"],
        ["Squeeze distribution component", summarizeDistributionComponent(pipeline.squeeze_component), "Short/long squeeze risk overlay"],
        ["Reserve distribution component", summarizeDistributionComponent(pipeline.reserve_component), "Fragility and reserve-liquidity overlay"],
        ["Final distribution payload", summarizeDistributionComponent(pipeline.final || distribution), "Participant-facing distribution after all stages"],
        ["Short crowding", micro.short_crowding, "Latent bearish crowding state"],
        ["Long crowding", micro.long_crowding, "Latent bullish crowding state"],
        ["Short stress", micro.short_stress, "Against-shorts pressure state"],
        ["Long stress", micro.long_stress, "Against-longs pressure state"],
        ["Short holding cost", micro.short_holding_cost, "Buy-cover pressure from adverse short crowding"],
        ["Long holding cost", micro.long_holding_cost, "Sell-liquidation pressure from adverse long crowding"],
        ["Liquidity fragility", micro.liquidity_fragility, "Slow-moving latent liquidity vulnerability"],
        ["Reserve activation", micro.reserve_activation_intensity, "Current hidden reserve interaction intensity"],
        ["Short squeeze risk", micro.short_squeeze_risk, "Nonlinear squeeze pressure against shorts"],
        ["Long squeeze risk", micro.long_squeeze_risk, "Nonlinear squeeze pressure against longs"],
      );
    } else {
      rows.push(
        ["Buy-probability shift", distribution.buy_probability_shift, "Aggregate directional pressure inherited by descendants"],
        ["Action-probability scale", `${formatNumber(distribution.action_probability_scale, 2)}x`, "Aggregate scaling exported to descendants"],
        ["Source count", String((modifier.event_contributions || []).length), "Propagated event source contributions"],
      );
    }
    assetBody.innerHTML = rows.map(([label, value, detail]) => `
      <tr>
        <td>${escapeHtml(label)}</td>
        <td>${typeof value === "number" ? formatSignedNumber(value, 3) : escapeHtml(String(value ?? "--"))}</td>
        <td>${escapeHtml(detail)}</td>
      </tr>
    `).join("");
  }

  const focusedNodeBody = document.getElementById("focused-node-table");
  if (!focusedNode) {
    focusedNodeBody.innerHTML = '<tr><td colspan="3">No focused node state is available.</td></tr>';
  } else {
    const micro = focusedNode.microstructure || {};
    const rows = [
      ["Node value", formatNumber(focusedNode.current_value, 2), focusedNode.node_name],
      ["Current return", `${formatSignedNumber((focusedNode.current_return || 0) * 100, 2)}%`, "Current-tick aggregate return"],
      ["Lagged return", `${formatSignedNumber((focusedNode.lagged_return || 0) * 100, 2)}%`, "Stored prior-tick return used for feedback"],
      ["Event fair value", formatNumber(focusedNode.event_current_value, 2), "Node event engine effective current value"],
      ["Expected fair value", formatNumber(focusedNode.expected_event_value, 2), "Lead-in expectation if active"],
      ["Persistent state effect", formatSignedNumber(focusedNode.persistent_state_effect, 2), "Actual persistent contribution on this node"],
      ["Volume", formatNumber(focusedNode.volume || 0, 0), "Current tick executed quantity across the selected scope"],
      ["Trade count", formatNumber(focusedNode.trade_count || 0, 0), "Current tick execution count across the selected scope"],
      ["Active transient count", String(focusedNode.active_transient_count || 0), "Live transient states"],
      ["Active persistent count", String(focusedNode.active_persistent_count || 0), "Live persistent states"],
      ["Scheduled count", String(focusedNode.scheduled_count || 0), "Upcoming scheduled events"],
    ];
    if (focusedNode.node_type === "asset") {
      rows.push(
        ["Short-term momentum", formatSignedNumber(micro.short_term_momentum || 0, 3), "Smoothed short-horizon price pressure"],
        ["Mid-term momentum", formatSignedNumber(micro.mid_term_momentum || 0, 3), "Smoothed medium-horizon price pressure"],
        ["Long-term momentum", formatSignedNumber(micro.long_term_momentum || 0, 3), "Smoothed long-horizon price pressure"],
        ["Reserve depth buy", formatNumber(micro.reserve_depth_buy || 0, 1), "Latent buy-side reserve depth"],
        ["Reserve depth sell", formatNumber(micro.reserve_depth_sell || 0, 1), "Latent sell-side reserve depth"],
        ["Reserve distance buy", formatNumber(micro.reserve_distance_buy || 0, 2), "Buy reserve distance in ticks"],
        ["Reserve distance sell", formatNumber(micro.reserve_distance_sell || 0, 2), "Sell reserve distance in ticks"],
      );
    }
    focusedNodeBody.innerHTML = rows.map(([label, value, detail]) => `
      <tr>
        <td>${escapeHtml(label)}</td>
        <td>${escapeHtml(String(value ?? "--"))}</td>
        <td>${escapeHtml(detail)}</td>
      </tr>
    `).join("");
  }

  const sourceRows = modifier ? [
    ...(modifier.event_contributions || []).map((row) => ({
      target: nodeId,
      source: row.source_node_id,
      kind: row.component || "event",
      family: row.source_family || "transient",
      distance: row.distance,
      driver: formatSignedNumber(row.raw_effect, 3),
      effect: row.propagated_effect,
    })),
    ...(modifier.return_feedback_contributions || []).map((row) => ({
      target: nodeId,
      source: row.source_node_id,
      kind: "return_feedback",
      distance: row.distance,
      driver: `${formatSignedNumber((row.lagged_return || 0) * 100, 2)}%`,
      effect: row.feedback_effect,
    })),
  ].sort((left, right) => Math.abs(right.effect || 0) - Math.abs(left.effect || 0)) : [];

  const sourceBody = document.getElementById("modifier-source-table");
  if (!sourceRows.length) {
    sourceBody.innerHTML = '<tr><td colspan="6">No propagated event or return-feedback contributions are active.</td></tr>';
  } else {
    sourceBody.innerHTML = sourceRows.slice(0, 20).map((row) => `
      <tr>
        <td>${escapeHtml(row.target)}</td>
        <td>${escapeHtml(row.source)}</td>
        <td>${escapeHtml(row.kind === "return_feedback" ? row.kind : `${row.family}/${row.kind}`)}</td>
        <td>${row.distance ?? "--"}</td>
        <td>${escapeHtml(String(row.driver))}</td>
        <td>${formatSignedNumber(row.effect, 3)}</td>
      </tr>
    `).join("");
  }

  const timestepOrder = modifierState.timestep_order || [];
  document.getElementById("modifier-timestep-order").textContent = timestepOrder.length
    ? timestepOrder.map((step, index) => `${index + 1}. ${step}`).join("\n")
    : "No timestep ordering is available.";
}

function renderSelectedAssetPriceChart(state) {
  const rows = getVisibleHistory(state).history;
  const assetId = chartFocusAssetId(state);
  const node = (state.hierarchy?.nodes || []).find((candidate) => candidate.id === assetId);
  const assetLabel = node?.metadata?.asset_id || node?.name || assetId || "Asset";

  renderTimeseriesPlot(
    "selected-asset-price-chart",
    rows,
    [{
      label: assetLabel,
      color: "#79a7ff",
      getValue: (row) => nodeHistoryPoint(row, assetId)?.current_value,
    }],
    {
      yLabel: "Price",
      yDigits: 2,
      emptyLabel: "Run the simulation to plot a selected asset series.",
    },
  );

  const latest = rows.length ? nodeHistoryPoint(rows[rows.length - 1], assetId) : null;
  document.getElementById("selected-price-summary").textContent = latest
    ? `${assetLabel} | last ${formatNumber(latest.current_value, 2)} | return ${formatSignedNumber((latest.current_return || 0) * 100, 2)}%`
    : "Selected asset price path over the visible window.";
}

function renderAggregateReturnChart(state) {
  const rows = getVisibleHistory(state).history;
  const nodes = state.hierarchy?.nodes || [];
  const nodeMap = new Map(nodes.map((node) => [node.id, node]));
  const assetId = chartFocusAssetId(state);
  const path = [];
  let current = nodeMap.get(assetId);
  while (current) {
    path.push(current.id);
    current = current.parent_id ? nodeMap.get(current.parent_id) : null;
  }
  const [assetNodeId, industryNodeId, sectorNodeId, marketNodeId] = path;

  renderTimeseriesPlot(
    "aggregate-return-chart",
    rows,
    [
      {
        label: "Market %",
        color: "#f7c86b",
        getValue: (row) => (nodeHistoryPoint(row, marketNodeId)?.current_return || 0) * 100,
      },
      {
        label: "Sector %",
        color: "#79a7ff",
        getValue: (row) => (nodeHistoryPoint(row, sectorNodeId)?.current_return || 0) * 100,
      },
      {
        label: "Industry %",
        color: "#2fbf71",
        getValue: (row) => (nodeHistoryPoint(row, industryNodeId)?.current_return || 0) * 100,
      },
      {
        label: "Asset %",
        color: "#f4a259",
        dasharray: "6 4",
        getValue: (row) => (nodeHistoryPoint(row, assetNodeId)?.current_return || 0) * 100,
      },
    ],
    {
      yLabel: "Return %",
      yDigits: 2,
      includeZero: true,
      zeroLine: true,
      emptyLabel: "No aggregate return data yet.",
    },
  );

  document.getElementById("aggregate-return-summary").textContent = [
    marketNodeId ? `Market ${nodeMap.get(marketNodeId)?.name || marketNodeId}` : null,
    sectorNodeId ? `Sector ${nodeMap.get(sectorNodeId)?.name || sectorNodeId}` : null,
    industryNodeId ? `Industry ${nodeMap.get(industryNodeId)?.name || industryNodeId}` : null,
  ].filter(Boolean).join(" | ");
}

function renderModifierContributionChart(state) {
  const rows = getVisibleHistory(state).history;
  const assetId = chartFocusAssetId(state);
  renderTimeseriesPlot(
    "modifier-contribution-chart",
    rows,
    [
      {
        label: "Transient",
        color: "#79a7ff",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.transient_term,
      },
      {
        label: "Expected",
        color: "#f7c86b",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.expected_term,
      },
      {
        label: "Surprise",
        color: "#ff8f8f",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.surprise_term,
      },
      {
        label: "Persistent",
        color: "#2fbf71",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.persistent_term,
      },
      {
        label: "Net event",
        color: "#9ad1d4",
        dasharray: "6 4",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.propagated_event_term,
      },
    ],
    {
      yLabel: "Modifier",
      yDigits: 3,
      includeZero: true,
      zeroLine: true,
      emptyLabel: "No selected-asset modifier history yet.",
    },
  );

  document.getElementById("modifier-contribution-summary").textContent =
    `Transient, expected, surprise, persistent, and total propagated-event terms for ${assetId || "--"}.`;
}

function renderExpectedRealizedChart(state) {
  const rows = getVisibleHistory(state).history;
  const nodeId = chartFocusNodeId(state);
  const recentEvents = (state.event_state?.recent_events || []).filter((row) => row.node_id === nodeId);
  const releaseMarkers = recentEvents
    .filter((row) => String(row.event_type || "").includes("current_value"))
    .map((row) => ({ tick: row.tick, color: "#f7c86b" }));

  renderTimeseriesPlot(
    "expected-realized-chart",
    rows,
    [
      {
        label: "Expected value",
        color: "#f7c86b",
        dasharray: "6 4",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.expected_event_value,
      },
      {
        label: "Event value",
        color: "#79a7ff",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.event_current_value,
      },
      {
        label: "Node value",
        color: "#2fbf71",
        dasharray: "2 4",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.current_value,
      },
    ],
    {
      yLabel: "Value",
      yDigits: 2,
      markers: releaseMarkers,
      emptyLabel: "No expected-vs-realized history yet.",
    },
  );

  document.getElementById("expected-realized-summary").textContent =
    `Expected and realized series for ${nodeId || "--"} with release markers in the visible window.`;
}

function renderPersistentEffectChart(state) {
  const rows = getVisibleHistory(state).history;
  const nodeId = chartFocusNodeId(state);
  renderTimeseriesPlot(
    "persistent-effect-chart",
    rows,
    [
      {
        label: "Persistent state",
        color: "#2fbf71",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.persistent_state_effect,
      },
      {
        label: "Propagated term",
        color: "#79a7ff",
        dasharray: "6 4",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.modifier?.persistent_term,
      },
    ],
    {
      yLabel: "Persistent",
      yDigits: 3,
      includeZero: true,
      zeroLine: true,
      emptyLabel: "No persistent-state history yet.",
    },
  );

  document.getElementById("persistent-effect-summary").textContent =
    `Actual persistent-state contribution and propagated persistent term for ${nodeId || "--"}.`;
}

function renderParentFeedbackChart(state) {
  const rows = getVisibleHistory(state).history;
  const assetId = chartFocusAssetId(state);
  const nodes = state.hierarchy?.nodes || [];
  const nodeMap = new Map(nodes.map((node) => [node.id, node]));
  const assetNode = nodeMap.get(assetId);
  const parentNode = assetNode?.parent_id ? nodeMap.get(assetNode.parent_id) : null;

  renderTimeseriesPlot(
    "parent-feedback-chart",
    rows,
    [
      {
        label: "Feedback term",
        color: "#f4a259",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.return_feedback_term,
      },
      {
        label: "Net bias",
        color: "#79a7ff",
        dasharray: "6 4",
        getValue: (row) => nodeHistoryPoint(row, assetId)?.modifier?.net_bias,
      },
      {
        label: parentNode ? `${parentNode.name} lagged %` : "Parent lagged %",
        color: "#f7c86b",
        dasharray: "2 4",
        getValue: (row) => (nodeHistoryPoint(row, parentNode?.id)?.lagged_return || 0) * 100,
      },
    ],
    {
      yLabel: "Feedback",
      yDigits: 3,
      includeZero: true,
      zeroLine: true,
      emptyLabel: "No lagged-feedback history yet.",
    },
  );

  document.getElementById("parent-feedback-summary").textContent =
    `Selected asset feedback term with parent lagged return context${parentNode ? ` from ${parentNode.name}` : ""}.`;
}

function renderValidationCharts(state) {
  renderSelectedAssetPriceChart(state);
  renderAggregateReturnChart(state);
  renderModifierContributionChart(state);
  renderExpectedRealizedChart(state);
  renderPersistentEffectChart(state);
  renderParentFeedbackChart(state);
}

function appendPerformanceBreakdown(lines, breakdown) {
  const functionHierarchy = Array.isArray(breakdown?.function_hierarchy) ? breakdown.function_hierarchy : [];
  const functionCalls = Array.isArray(breakdown?.function_calls) ? breakdown.function_calls : [];
  if (!functionHierarchy.length && !functionCalls.length) {
    return;
  }
  lines.push("");
  lines.push("Function Hierarchy:");
  lines.push(...functionHierarchy);
  lines.push("");
  lines.push("Function Calls:");
  lines.push(...functionCalls);
}

function realTicksPerSecond(runnerPerformance) {
  const averageStepMs = runnerPerformance?.average_step_ms;
  const averageSleepMs = runnerPerformance?.average_sleep_ms;
  if (averageStepMs === null || averageStepMs === undefined || averageSleepMs === null || averageSleepMs === undefined) {
    return null;
  }
  const cycleMs = Number(averageStepMs) + Number(averageSleepMs);
  if (!(cycleMs > 0)) {
    return null;
  }
  return 1000 / cycleMs;
}

function renderPerformancePanel(state) {
  const summary = document.getElementById("performance-summary");
  const box = document.getElementById("performance-box");
  const runtime = state.runtime || {};
  const runnerPerformance = runtime.performance || {};
  const simulationPerformance = state.performance || {};
  const breakdown = simulationPerformance.breakdown || {};
  const averageRealTicksPerSecond = realTicksPerSecond(runnerPerformance);

  if (!runnerPerformance.enabled && !simulationPerformance.enabled) {
    const lines = [
      "Performance tracking is disabled.",
      "",
      "Use \"Reset To Default\" to reopen startup settings, enable \"Track performance bottlenecks\", then relaunch the market to collect timings.",
    ];
    appendPerformanceBreakdown(lines, breakdown);
    summary.textContent = "Performance tracking is disabled. World-step breakdown is shown below.";
    box.textContent = lines.join("\n");
    return;
  }

  const latest = simulationPerformance.latest || {};
  const timingSummary = simulationPerformance.summary || {};
  const latestStageTimings = latest.stage_timings_ms || {};
  const latestStageDetailTimings = latest.stage_detail_timings_ms || {};
  const averageStageTimings = timingSummary.average_stage_timings_ms || {};
  const averageStageDetailTimings = timingSummary.average_stage_detail_timings_ms || {};
  const averageAssetStageTimings = timingSummary.average_asset_stage_timings_ms || {};
  const averageAssetDetailTimings = timingSummary.average_asset_detail_timings_ms || {};
  const slowestAsset = latest.slowest_asset || {};
  const slowestAssetDetailTimings = slowestAsset.detail_timings_ms || {};
  const lines = [
    `Enabled: yes`,
    `Samples: ${simulationPerformance.sample_count || runnerPerformance.sample_count || 0}`,
    `Average compute: ${formatNumber(runnerPerformance.average_step_ms ?? timingSummary.average_total_ms ?? latest.total_ms, 1)} ms`,
    `Average throttle sleep: ${runnerPerformance.average_sleep_ms === null || runnerPerformance.average_sleep_ms === undefined ? "--" : `${formatNumber(runnerPerformance.average_sleep_ms, 1)} ms`}`,
    `Average utilization: ${runnerPerformance.average_utilization === null || runnerPerformance.average_utilization === undefined ? "--" : `${formatNumber(runnerPerformance.average_utilization * 100, 1)}%`}`,
    `Real ticks per second: ${formatNumber(averageRealTicksPerSecond, 1)}`,
    `Latest bottleneck: ${latest.bottleneck_stage || timingSummary.bottleneck_stage || "--"} (${formatNumber(latest.bottleneck_ms ?? timingSummary.bottleneck_ms, 1)} ms)`,
    `Slowest asset: ${slowestAsset.asset_id || "--"} (${formatNumber(slowestAsset.total_ms, 1)} ms)`,
    "",
    "Latest stage timings (ms):",
    ...Object.entries(latestStageTimings)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
    "",
    "Average stage timings (ms):",
    ...Object.entries(averageStageTimings)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
    "",
    "Latest detailed stage timings (ms):",
    ...Object.entries(latestStageDetailTimings)
      .filter(([, value]) => Number(value) > 0)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
    "",
    "Average detailed stage timings (ms):",
    ...Object.entries(averageStageDetailTimings)
      .filter(([, value]) => Number(value) > 0)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
    "",
    "Average asset sub-stage timings (ms):",
    ...Object.entries(averageAssetStageTimings)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
    "",
    "Average asset detailed timings (ms):",
    ...Object.entries(averageAssetDetailTimings)
      .filter(([, value]) => Number(value) > 0)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
    "",
    `Latest slowest asset detailed timings (ms): ${slowestAsset.asset_id || "--"}`,
    ...Object.entries(slowestAssetDetailTimings)
      .filter(([, value]) => Number(value) > 0)
      .sort((left, right) => right[1] - left[1])
      .map(([name, value]) => `  ${name}: ${formatNumber(value, 1)}`),
  ];
  appendPerformanceBreakdown(lines, breakdown);

  summary.textContent = [
    `Compute ${formatNumber(runnerPerformance.average_step_ms ?? timingSummary.average_total_ms ?? latest.total_ms, 1)} ms`,
    runnerPerformance.average_sleep_ms === null || runnerPerformance.average_sleep_ms === undefined
      ? null
      : `Throttle ${formatNumber(runnerPerformance.average_sleep_ms, 1)} ms`,
    averageRealTicksPerSecond === null ? null : `Real ${formatNumber(averageRealTicksPerSecond, 1)} tps`,
    `Bottleneck ${latest.bottleneck_stage || timingSummary.bottleneck_stage || "--"}`,
  ].filter(Boolean).join(" | ");
  box.textContent = lines.join("\n");
}

function renderRuntimeControls(state) {
  const runtime = state.runtime || {};
  const runnerPerformance = runtime.performance || {};
  const simulationPerformance = state.performance || {};
  const tickLimit = state.config?.n_ticks ?? runtime.tick_limit ?? 0;
  const remaining = state.remaining_ticks ?? runtime.remaining_ticks;
  const isRunning = Boolean(runtime.is_running);
  const isUnbounded = tickLimit === 0;
  const isDone = Boolean(state.done);

  const status = document.getElementById("runtime-status");
  const detail = document.getElementById("runtime-detail");
  status.textContent = isRunning ? "Running" : (isDone ? "Finished" : "Paused");
  status.className = `status-badge ${isRunning ? "running" : (isDone ? "finished" : "paused")}`;

  const remainingText = isUnbounded ? "Remaining: unbounded" : `Remaining: ${remaining ?? 0}`;
  const detailBits = [
    `${isUnbounded ? "Unbounded" : "Bounded"}`,
    `${formatNumber(runtime.ticks_per_second || getTicksPerSecond(), 1)} tps`,
    remainingText,
  ];
  if (runnerPerformance.enabled || simulationPerformance.enabled) {
    const averageStepMs = runnerPerformance.average_step_ms
      ?? simulationPerformance.summary?.average_total_ms
      ?? simulationPerformance.latest?.total_ms;
    const averageSleepMs = runnerPerformance.average_sleep_ms;
    const bottleneckStage = simulationPerformance.summary?.bottleneck_stage
      || simulationPerformance.latest?.bottleneck_stage;
    const bottleneckMs = simulationPerformance.summary?.bottleneck_ms
      ?? simulationPerformance.latest?.bottleneck_ms;
    if (averageStepMs !== undefined && averageStepMs !== null) {
      detailBits.push(`Compute ${formatNumber(averageStepMs, 1)} ms`);
    }
    if (averageSleepMs !== undefined && averageSleepMs !== null) {
      detailBits.push(`Throttle ${formatNumber(averageSleepMs, 1)} ms`);
    }
    if (bottleneckStage) {
      detailBits.push(`Bottleneck ${bottleneckStage}${bottleneckMs !== undefined && bottleneckMs !== null ? ` ${formatNumber(bottleneckMs, 1)} ms` : ""}`);
    }
  }
  detail.textContent = detailBits.join(" | ");

  document.getElementById("start-btn").disabled = isRunning || isDone;
  document.getElementById("pause-btn").disabled = !isRunning;
  document.getElementById("step-btn").disabled = isRunning;
  document.getElementById("step10-btn").disabled = isRunning;
  document.getElementById("run-btn").disabled = isRunning || isUnbounded || isDone;
  document.getElementById("run-btn").textContent = isUnbounded ? "Continuous Mode" : "Run Remaining";
}

function renderViewControls(state) {
  const followButton = document.getElementById("follow-view-btn");
  const resetButton = document.getElementById("reset-view-btn");
  const hasHistory = Boolean(state.history?.length);
  followButton.disabled = !hasHistory;
  resetButton.disabled = !hasHistory;
  followButton.textContent = stateStore.view.autoFollow ? "Following Live" : "Follow Live";
}

function formatMaybePrice(value) {
  return Number.isFinite(Number(value)) ? formatNumber(Number(value), 2) : "--";
}

function orderAdaptiveState(order, liveAdaptiveMap = null) {
  if (liveAdaptiveMap && liveAdaptiveMap.has(order.order_id)) {
    return liveAdaptiveMap.get(order.order_id);
  }
  return order.adaptive_state || order.metadata?.adaptive_state || null;
}

function adaptiveStateText(order, adaptiveState) {
  if (!adaptiveState) {
    return "Static order";
  }
  const ageTicks = adaptiveState.age_ticks ?? order.lifecycle_age_ticks ?? order.age_ticks ?? 0;
  const workingPrice = adaptiveState.working_price ?? order.working_price ?? order.price;
  return [
    `anchor ${formatMaybePrice(adaptiveState.anchor_price)}`,
    `working ${formatMaybePrice(workingPrice)}`,
    `desired ${formatMaybePrice(adaptiveState.live_desired_price)}`,
    `freeze ${adaptiveState.freeze_active ? "on" : "off"}`,
    `stage ${adaptiveState.escalation_stage ?? 0}`,
    `reprices ${adaptiveState.repricing_count ?? 0}`,
    `age ${ageTicks}`,
    `remaining ${adaptiveState.remaining_quantity ?? order.remaining_quantity ?? order.quantity ?? 0}`,
  ].join(" | ");
}

function renderBook(state) {
  const depthLevels = getDepthLevels();
  const node = selectedInspectionNode(state);
  const bookView = inspectionBookView(state);
  const bidsBody = document.getElementById("bids-table");
  const asksBody = document.getElementById("asks-table");
  const detailBody = document.getElementById("book-detail-table");
  const summary = document.getElementById("book-summary");
  const participantState = node?.type === "asset"
    ? (state.participant_state_by_asset?.[node.id] || state.participant_state)
    : null;
  const liveAdaptiveMap = new Map((participantState?.adaptive_orders || []).map((row) => [row.order_id, row]));

  if (!bookView?.book) {
    bidsBody.innerHTML = '<tr><td colspan="4">No direct book.</td></tr>';
    asksBody.innerHTML = '<tr><td colspan="4">No direct book.</td></tr>';
    detailBody.innerHTML = '<tr><td colspan="10">Aggregate nodes do not have a single consolidated order book.</td></tr>';
    summary.textContent = `View ${nodeLabel(node)} | No direct order book for aggregate selections.`;
    return;
  }

  const book = bookView.book;

  const ladderRows = (items) => items.slice(0, depthLevels).map((row) => `
    <tr>
      <td>${formatNumber(row.price, 2)}</td>
      <td>${row.quantity}</td>
      <td>${row.order_count}</td>
      <td>${row.cumulative_quantity}</td>
    </tr>`).join("");

  bidsBody.innerHTML = ladderRows(book.bids || []);
  asksBody.innerHTML = ladderRows(book.asks || []);

  const visibleOrders = [
    ...(book.bid_levels || []).slice(0, depthLevels).flatMap((level) => level.orders || []),
    ...(book.ask_levels || []).slice(0, depthLevels).flatMap((level) => level.orders || []),
  ];

  if (!visibleOrders.length) {
    detailBody.innerHTML = '<tr><td colspan="10">No resting orders in the visible depth.</td></tr>';
  } else {
    detailBody.innerHTML = visibleOrders.map((order) => `
      <tr class="side-${order.side}">
        <td>${order.side}</td>
        <td>${formatNumber(order.price, 2)}</td>
        <td>${order.queue_position}</td>
        <td>${order.owner_id}</td>
        <td>${order.order_type}</td>
        <td>${order.original_quantity}</td>
        <td>${order.filled_quantity}</td>
        <td>${order.remaining_quantity}</td>
        <td>${order.order_type === "adaptive" ? (order.lifecycle_age_ticks ?? order.age_ticks ?? 0) : (order.age_ticks ?? 0)}</td>
        <td>${escapeHtml(adaptiveStateText(order, orderAdaptiveState(order, liveAdaptiveMap)))}</td>
      </tr>
    `).join("");
  }

  summary.textContent =
    `View ${nodeLabel(node)} | Top ${depthLevels} levels | Bid orders ${book.total_bid_orders || 0} | Ask orders ${book.total_ask_orders || 0}`;
}

function renderTrades(state) {
  const trades = inspectionRows(state, "recent_fills_by_asset", "recent_fills");
  const body = document.getElementById("trades-table");
  if (!trades || !trades.length) {
    body.innerHTML = '<tr><td colspan="6">No trades yet.</td></tr>';
    return;
  }

  body.innerHTML = trades.slice(-20).reverse().map((trade) => `
    <tr>
      <td>${trade.tick}</td>
      <td>${escapeHtml(trade.asset_id || trade.display_name || trade.node_id || "--")}</td>
      <td>${formatNumber(trade.price, 2)}</td>
      <td>${trade.quantity}</td>
      <td>${trade.buyer_id}</td>
      <td>${trade.seller_id}</td>
    </tr>
  `).join("");
}

function renderWarnings(state) {
  const warnings = inspectionRows(state, "recent_rejections_by_asset", "recent_rejections");
  const body = document.getElementById("warnings-table");
  if (!warnings || !warnings.length) {
    body.innerHTML = '<tr><td colspan="4">No warnings or rejections.</td></tr>';
    return;
  }

  body.innerHTML = warnings.slice(-20).reverse().map((row) => `
    <tr>
      <td>${row.tick}</td>
      <td>${escapeHtml(row.asset_id || row.display_name || row.node_id || "--")}</td>
      <td>${row.order_id}</td>
      <td>${row.reason}</td>
    </tr>
  `).join("");
}

function renderRecentOrders(state) {
  const orders = inspectionRows(state, "recent_orders_by_asset", "recent_orders");
  const body = document.getElementById("orders-table");
  const summary = document.getElementById("recent-orders-summary");
  const node = selectedInspectionNode(state);
  if (!orders || !orders.length) {
    body.innerHTML = '<tr><td colspan="9">No participant order submissions yet.</td></tr>';
    summary.textContent = `View ${nodeLabel(node)} | Submission history only, not live working orders.`;
    return;
  }

  const visible = orders.slice(-40).reverse();
  const lifecycle = inspectionOrderLifecycle(state);
  const statusCounts = { live: 0, filled: 0, cancelled: 0, rejected: 0, partial: 0, submitted: 0 };
  const rows = visible.map((order) => {
    const status = resolveRecentOrderStatus(order, lifecycle);
    if (status.key === "resting" || status.key === "partial_resting") statusCounts.live += 1;
    else if (status.key === "filled") statusCounts.filled += 1;
    else if (status.key === "cancelled" || status.key === "partial_cancelled") statusCounts.cancelled += 1;
    else if (status.key === "rejected" || status.key === "partial_rejected") statusCounts.rejected += 1;
    else if (status.key === "partial_fill") statusCounts.partial += 1;
    else statusCounts.submitted += 1;
    return { order, status };
  });

  summary.textContent = [
    `View ${nodeLabel(node)}`,
    `Window: ${visible.length} submissions`,
    `Live ${statusCounts.live}`,
    `Filled ${statusCounts.filled}`,
    `Partial ${statusCounts.partial}`,
    `Cancelled ${statusCounts.cancelled}`,
    `Rejected ${statusCounts.rejected}`,
    `Pending ${statusCounts.submitted}`,
    "Submission history only",
  ].join(" | ");

  body.innerHTML = rows.map(({ order, status }) => `
    <tr class="row-${order.side}">
      <td>${order.tick}</td>
      <td>${escapeHtml(order.asset_id || order.display_name || order.node_id || "--")}</td>
      <td>${order.side}</td>
      <td>${order.order_type}</td>
      <td>${order.quantity}</td>
      <td>${order.limit_price === null ? "market" : formatNumber(order.limit_price, 2)}</td>
      <td>${order.order_id}</td>
      <td>${escapeHtml(status.label)}</td>
      <td>${escapeHtml(adaptiveStateText(order, orderAdaptiveState(order)))}</td>
    </tr>
  `).join("");
}

function drawAxisLabels(svg, plot, xTicks, yTicks, xScale, yScale, xFormatter, yFormatter, yTitle, xTitle = "Tick") {
  xTicks.forEach((tickValue) => {
    const x = xScale(tickValue);
    svg.appendChild(svgElement("line", { x1: x, y1: plot.top, x2: x, y2: plot.bottom, stroke: "#18212b", "stroke-width": 1 }));
    const label = svgElement("text", {
      x,
      y: plot.bottom + 18,
      fill: "#97a5b3",
      "font-size": 11,
      "text-anchor": "middle",
    });
    label.textContent = xFormatter(tickValue);
    svg.appendChild(label);
  });

  yTicks.forEach((tickValue) => {
    const y = yScale(tickValue);
    svg.appendChild(svgElement("line", { x1: plot.left, y1: y, x2: plot.right, y2: y, stroke: "#22303d", "stroke-width": 1 }));
    const label = svgElement("text", {
      x: plot.left - 8,
      y: y + 4,
      fill: "#97a5b3",
      "font-size": 11,
      "text-anchor": "end",
    });
    label.textContent = yFormatter(tickValue);
    svg.appendChild(label);
  });

  const xAxisTitle = svgElement("text", {
    x: (plot.left + plot.right) / 2,
    y: plot.bottom + 34,
    fill: "#97a5b3",
    "font-size": 12,
    "text-anchor": "middle",
  });
  xAxisTitle.textContent = xTitle;
  svg.appendChild(xAxisTitle);

  const yAxisTitle = svgElement("text", {
    x: plot.left,
    y: plot.top - 8,
    fill: "#97a5b3",
    "font-size": 12,
    "text-anchor": "start",
  });
  yAxisTitle.textContent = yTitle;
  svg.appendChild(yAxisTitle);
}

function drawSeriesSegments(svg, rows, getValue, xScale, yScale, attrs) {
  let segment = [];
  const flush = () => {
    if (segment.length < 2) {
      segment = [];
      return;
    }
    svg.appendChild(svgElement("polyline", {
      points: segment.map((point) => `${point.x},${point.y}`).join(" "),
      fill: "none",
      stroke: attrs.stroke,
      "stroke-width": attrs.width || 2,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      opacity: attrs.opacity ?? 0.95,
      "stroke-dasharray": attrs.dasharray || null,
    }));
    segment = [];
  };

  rows.forEach((row) => {
    const value = getValue(row);
    if (!Number.isFinite(value)) {
      flush();
      return;
    }
    segment.push({ x: xScale(row.tick), y: yScale(value) });
  });
  flush();
}

function renderTimeseriesPlot(svgId, rows, seriesList, options = {}) {
  const svg = document.getElementById(svgId);
  clearSvg(svg);
  const plot = getChartPlot("generic", svg);
  const { width, height } = plot;

  const finiteValues = seriesList.flatMap((series) => rows.map((row) => series.getValue(row)).filter(Number.isFinite));
  if (!rows.length || !finiteValues.length) {
    const label = svgElement("text", { x: width / 2, y: height / 2, fill: "#97a5b3", "font-size": 13, "text-anchor": "middle" });
    label.textContent = options.emptyLabel || "No series data yet.";
    svg.appendChild(label);
    return;
  }

  const minTick = rows[0].tick;
  const maxTick = rows[rows.length - 1].tick;
  let yMin = Math.min(...finiteValues, ...(options.includeZero ? [0] : []));
  let yMax = Math.max(...finiteValues, ...(options.includeZero ? [0] : []));
  if (yMin === yMax) {
    yMin -= 1;
    yMax += 1;
  }
  const padding = Math.max(1e-6, (yMax - yMin) * 0.12);
  yMin -= padding;
  yMax += padding;

  const xScale = makeScale(minTick, maxTick, plot.left, plot.right);
  const yScale = makeScale(yMin, yMax, plot.bottom, plot.top);
  const xTicks = getLinearTicks(minTick, maxTick, 6, true);
  const yTicks = getLinearTicks(yMin, yMax, 5);

  svg.appendChild(svgElement("rect", {
    x: plot.left,
    y: plot.top,
    width: plot.right - plot.left,
    height: plot.bottom - plot.top,
    fill: "#0d1117",
  }));

  drawAxisLabels(
    svg,
    plot,
    xTicks,
    yTicks,
    xScale,
    yScale,
    (value) => String(value),
    (value) => formatNumber(value, options.yDigits ?? 2),
    options.yLabel || "Value",
  );
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.bottom, x2: plot.right, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.top, x2: plot.left, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));

  if (options.zeroLine && yMin < 0 && yMax > 0) {
    svg.appendChild(svgElement("line", {
      x1: plot.left,
      y1: yScale(0),
      x2: plot.right,
      y2: yScale(0),
      stroke: "#516579",
      "stroke-width": 1,
      "stroke-dasharray": "4 4",
    }));
  }

  (options.markers || []).forEach((marker) => {
    if (!Number.isFinite(marker.tick) || marker.tick < minTick || marker.tick > maxTick) return;
    const x = xScale(marker.tick);
    svg.appendChild(svgElement("line", {
      x1: x,
      y1: plot.top,
      x2: x,
      y2: plot.bottom,
      stroke: marker.color || "#f7c86b",
      "stroke-width": 1.2,
      "stroke-dasharray": marker.dasharray || "6 4",
      opacity: 0.9,
    }));
  });

  seriesList.forEach((series) => {
    drawSeriesSegments(svg, rows, series.getValue, xScale, yScale, {
      stroke: series.color,
      width: series.width || 2.2,
      dasharray: series.dasharray,
      opacity: series.opacity,
    });
  });

  const legendX = plot.left + 10;
  let legendY = plot.top + 8;
  seriesList.forEach((series) => {
    svg.appendChild(svgElement("line", {
      x1: legendX,
      y1: legendY,
      x2: legendX + 18,
      y2: legendY,
      stroke: series.color,
      "stroke-width": 2.4,
      "stroke-linecap": "round",
      "stroke-dasharray": series.dasharray || null,
    }));
    const label = svgElement("text", {
      x: legendX + 24,
      y: legendY + 4,
      fill: "#c3d0dd",
      "font-size": 11,
      "text-anchor": "start",
    });
    label.textContent = series.label;
    svg.appendChild(label);
    legendY += 16;
  });
}

function renderCurvePlot(svgId, seriesList, options = {}) {
  const svg = document.getElementById(svgId);
  clearSvg(svg);
  const plot = getChartPlot("generic", svg);
  const { width, height } = plot;
  const allPoints = seriesList.flatMap((series) => (series.points || []).filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y)));
  if (!allPoints.length) {
    const label = svgElement("text", { x: width / 2, y: height / 2, fill: "#97a5b3", "font-size": 13, "text-anchor": "middle" });
    label.textContent = options.emptyLabel || "No curve data yet.";
    svg.appendChild(label);
    return;
  }

  let xMin = Math.min(...allPoints.map((point) => point.x));
  let xMax = Math.max(...allPoints.map((point) => point.x));
  let yMin = Math.min(...allPoints.map((point) => point.y), ...(options.includeZero ? [0] : []));
  let yMax = Math.max(...allPoints.map((point) => point.y), ...(options.includeZero ? [0] : []));
  if (xMin === xMax) {
    xMin -= 1;
    xMax += 1;
  }
  if (yMin === yMax) {
    yMin -= 1;
    yMax += 1;
  }
  const yPadding = Math.max(1e-6, (yMax - yMin) * 0.12);
  const xPadding = Math.max(1e-6, (xMax - xMin) * 0.05);
  yMin -= yPadding;
  yMax += yPadding;
  xMin -= xPadding;
  xMax += xPadding;

  const xScale = makeScale(xMin, xMax, plot.left, plot.right);
  const yScale = makeScale(yMin, yMax, plot.bottom, plot.top);
  const xTicks = getLinearTicks(xMin, xMax, 6);
  const yTicks = getLinearTicks(yMin, yMax, 5);

  svg.appendChild(svgElement("rect", {
    x: plot.left,
    y: plot.top,
    width: plot.right - plot.left,
    height: plot.bottom - plot.top,
    fill: "#0d1117",
  }));

  drawAxisLabels(
    svg,
    plot,
    xTicks,
    yTicks,
    xScale,
    yScale,
    (value) => (options.xFormatter ? options.xFormatter(value) : formatNumber(value, 1)),
    (value) => (options.yFormatter ? options.yFormatter(value) : formatNumber(value, options.yDigits ?? 2)),
    options.yLabel || "Value",
    options.xLabel || "X",
  );
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.bottom, x2: plot.right, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.top, x2: plot.left, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));

  if (options.zeroLine && yMin < 0 && yMax > 0) {
    svg.appendChild(svgElement("line", {
      x1: plot.left,
      y1: yScale(0),
      x2: plot.right,
      y2: yScale(0),
      stroke: "#516579",
      "stroke-width": 1,
      "stroke-dasharray": "4 4",
    }));
  }

  seriesList.forEach((series) => {
    const points = (series.points || [])
      .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y))
      .map((point) => `${xScale(point.x)},${yScale(point.y)}`)
      .join(" ");
    if (!points) return;
    svg.appendChild(svgElement("polyline", {
      points,
      fill: "none",
      stroke: series.color,
      "stroke-width": series.width || 2.2,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      opacity: series.opacity ?? 0.95,
      "stroke-dasharray": series.dasharray || null,
    }));
  });

  const legendX = plot.left + 10;
  let legendY = plot.top + 8;
  seriesList.forEach((series) => {
    svg.appendChild(svgElement("line", {
      x1: legendX,
      y1: legendY,
      x2: legendX + 18,
      y2: legendY,
      stroke: series.color,
      "stroke-width": 2.4,
      "stroke-linecap": "round",
      "stroke-dasharray": series.dasharray || null,
    }));
    const label = svgElement("text", {
      x: legendX + 24,
      y: legendY + 4,
      fill: "#c3d0dd",
      "font-size": 11,
      "text-anchor": "start",
    });
    label.textContent = series.label;
    svg.appendChild(label);
    legendY += 16;
  });
}

function renderAnalyticsPlaceholder(message = "Loading analytics.") {
  document.getElementById("options-summary-text").textContent = message;
  document.getElementById("options-smile-summary").textContent = "Selected maturity strike slice.";
  document.getElementById("options-parameter-table").innerHTML = '<tr><td colspan="7">No options analytics yet.</td></tr>';
  document.getElementById("options-quote-table").innerHTML = '<tr><td colspan="5">No smile quotes yet.</td></tr>';
  renderCurvePlot("options-term-chart", [], { emptyLabel: message });
  renderCurvePlot("options-smile-chart", [], { emptyLabel: message });

  document.getElementById("short-interest-summary-text").textContent = message;
  document.getElementById("short-interest-table").innerHTML = '<tr><td colspan="3">No short-interest analytics yet.</td></tr>';
  renderTimeseriesPlot("short-interest-chart", [], [], { emptyLabel: message });

  document.getElementById("prv-summary-text").textContent = message;
  document.getElementById("prv-curve-summary").textContent = "Compare realized anchor, PRV proxy, and a selected model.";
  document.getElementById("prv-history-caption").textContent = "Annualized realized vol, proxy forecast, and proxy premium over time.";
  renderTimeseriesPlot("prv-chart", [], [], { emptyLabel: message });
  renderCurvePlot("prv-curve-chart", [], { emptyLabel: message });

  document.getElementById("rates-summary-text").textContent = message;
  document.getElementById("rates-table").innerHTML = '<tr><td colspan="7">No rate analytics yet.</td></tr>';
  renderCurvePlot("rates-term-chart", [], { emptyLabel: message });
}

function nearestMaturityRow(maturities, targetTicks) {
  if (!maturities?.length) return null;
  return maturities.reduce((best, row) => (
    !best || Math.abs((row.maturity_ticks || 0) - targetTicks) < Math.abs((best.maturity_ticks || 0) - targetTicks)
      ? row
      : best
  ), null);
}

function renderOptionsAnalyticsPanel(state, analytics) {
  const options = analytics?.options;
  if (!options?.maturities?.length) {
    document.getElementById("options-summary-text").textContent = "No options analytics returned.";
    document.getElementById("options-parameter-table").innerHTML = '<tr><td colspan="7">No options analytics returned.</td></tr>';
    document.getElementById("options-quote-table").innerHTML = '<tr><td colspan="5">No smile quotes returned.</td></tr>';
    renderCurvePlot("options-term-chart", [], { emptyLabel: "No options analytics returned." });
    renderCurvePlot("options-smile-chart", [], { emptyLabel: "No options analytics returned." });
    return;
  }

  const optionControls = getOptionsAnalyticsControls();
  const maturityOptions = options.maturities.map((row) => ({
    value: String(Math.round(row.maturity_ticks)),
    label: `${Math.round(row.maturity_ticks)}t`,
  }));
  const selectedMaturity = nearestMaturityRow(options.maturities, optionControls.smileMaturityTicks || 21) || options.maturities[0];
  setSelectOptions("options-smile-maturity-select", maturityOptions, String(Math.round(selectedMaturity.maturity_ticks)));

  const smileCurve = (options.smile_curves || []).find((row) => Math.round(row.maturity_ticks) === Math.round(selectedMaturity.maturity_ticks))
    || options.smile_curves[0];
  const smileMetric = optionControls.smileMetric;
  const metricLabelMap = {
    call_ivs: "Call IV %",
    put_ivs: "Put IV %",
    call_prices: "Call Price",
    put_prices: "Put Price",
  };

  renderCurvePlot(
    "options-term-chart",
    [
      {
        label: "ATM IV %",
        color: "#79a7ff",
        points: options.maturities.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.parameters.atm_vol || 0) })),
      },
      {
        label: "Event bump %",
        color: "#f7c86b",
        dasharray: "6 4",
        points: options.maturities.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.parameters.event_bump || 0) })),
      },
      {
        label: "Stress prem %",
        color: "#f4a259",
        dasharray: "2 4",
        points: options.maturities.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.parameters.stress_premium || 0) })),
      },
    ],
    {
      xLabel: "Maturity",
      xFormatter: (value) => `${Math.round(value)}t`,
      yFormatter: (value) => `${formatNumber(value, 2)}%`,
      yLabel: "Vol / Premium %",
      includeZero: true,
      emptyLabel: "No ATM term structure data.",
    },
  );

  const smileValues = (smileCurve?.[smileMetric] || []).map((value) => (
    smileMetric.includes("ivs") ? 100 * Number(value || 0) : Number(value || 0)
  ));
  renderCurvePlot(
    "options-smile-chart",
    [
      {
        label: metricLabelMap[smileMetric] || smileMetric,
        color: "#79a7ff",
        points: (smileCurve?.strikes || []).map((strike, index) => ({
          x: Number(strike),
          y: Number(smileValues[index] || 0),
        })),
      },
      {
        label: "Call IV %",
        color: "#2fbf71",
        dasharray: smileMetric === "call_ivs" ? null : "6 4",
        points: (smileCurve?.strikes || []).map((strike, index) => ({
          x: Number(strike),
          y: 100 * Number(smileCurve?.call_ivs?.[index] || 0),
        })),
      },
      {
        label: "Put IV %",
        color: "#f4a259",
        dasharray: smileMetric === "put_ivs" ? null : "2 4",
        points: (smileCurve?.strikes || []).map((strike, index) => ({
          x: Number(strike),
          y: 100 * Number(smileCurve?.put_ivs?.[index] || 0),
        })),
      },
    ],
    {
      xLabel: "Strike",
      xFormatter: (value) => formatNumber(value, 2),
      yFormatter: (value) => smileMetric.includes("ivs") ? `${formatNumber(value, 2)}%` : formatNumber(value, 2),
      yLabel: metricLabelMap[smileMetric] || smileMetric,
      emptyLabel: "No smile curve data.",
    },
  );

  document.getElementById("options-summary-text").textContent = [
    `${options.symbol || options.asset_id} @ ${formatNumber(options.spot, 2)}`,
    `model ${options.model}`,
    `analytics tick ${analytics.tick}`,
    `convexity viol ${options.checks?.no_arbitrage?.convexity_violations || 0}`,
    `calendar viol ${options.checks?.no_arbitrage?.calendar_violations || 0}`,
  ].join(" | ");
  document.getElementById("options-smile-summary").textContent =
    `${Math.round(selectedMaturity.maturity_ticks)}t smile | metric ${metricLabelMap[smileMetric] || smileMetric} | spans event ${selectedMaturity.spans_known_event ? "yes" : "no"}`;

  document.getElementById("options-parameter-table").innerHTML = options.maturities.map((row) => `
    <tr>
      <td>${Math.round(row.maturity_ticks)}t</td>
      <td>${formatNumber(100 * row.parameters.atm_vol, 2)}%</td>
      <td>${formatNumber(row.parameters.downside_skew, 3)}</td>
      <td>${formatNumber(row.parameters.upside_skew, 3)}</td>
      <td>${formatNumber(row.parameters.curvature, 3)}</td>
      <td>${formatNumber(100 * row.parameters.event_bump, 2)}%</td>
      <td>${formatNumber(100 * row.parameters.stress_premium, 2)}%</td>
    </tr>
  `).join("");

  document.getElementById("options-quote-table").innerHTML = (smileCurve?.strikes || []).map((strike, index) => `
    <tr>
      <td>${formatNumber(strike, 2)}</td>
      <td>${formatNumber(100 * Number(smileCurve.call_ivs?.[index] || 0), 2)}%</td>
      <td>${formatNumber(100 * Number(smileCurve.put_ivs?.[index] || 0), 2)}%</td>
      <td>${formatNumber(smileCurve.call_prices?.[index], 3)}</td>
      <td>${formatNumber(smileCurve.put_prices?.[index], 3)}</td>
    </tr>
  `).join("");
}

function renderShortInterestPanel(analytics) {
  const payload = analytics?.short_interest;
  if (!payload?.series?.length) {
    document.getElementById("short-interest-summary-text").textContent = "No short-interest analytics returned.";
    document.getElementById("short-interest-table").innerHTML = '<tr><td colspan="3">No short-interest analytics returned.</td></tr>';
    renderTimeseriesPlot("short-interest-chart", [], [], { emptyLabel: "No short-interest analytics returned." });
    return;
  }

  renderTimeseriesPlot(
    "short-interest-chart",
    payload.series,
    [
      {
        label: "Short % float",
        color: "#79a7ff",
        getValue: (row) => row.short_interest_pct,
      },
      {
        label: "Utilization %",
        color: "#f7c86b",
        getValue: (row) => row.utilization_pct,
      },
      {
        label: "Squeeze risk %",
        color: "#ff8f8f",
        dasharray: "6 4",
        getValue: (row) => row.squeeze_risk_pct,
      },
      {
        label: "Borrow pressure %",
        color: "#2fbf71",
        dasharray: "2 4",
        getValue: (row) => row.borrow_pressure_pct,
      },
    ],
    {
      yLabel: "Percent",
      yDigits: 1,
      includeZero: true,
      emptyLabel: "No short-interest analytics returned.",
    },
  );

  const summary = payload.summary || {};
  document.getElementById("short-interest-summary-text").textContent = [
    `${payload.asset_id} proxy`,
    `analytics tick ${analytics.tick}`,
    `short ${formatNumber(summary.short_interest_pct, 1)}%`,
    `util ${formatNumber(summary.utilization_pct, 1)}%`,
    `dtc ${formatNumber(summary.days_to_cover, 2)}`,
    `adv ${formatNumber(summary.average_daily_volume, 0)}`,
  ].join(" | ");

  const rows = [
    ["Short interest % float", `${formatNumber(summary.short_interest_pct, 1)}%`, "Crowding, stress, squeeze, and fragility proxy"],
    ["Utilization", `${formatNumber(summary.utilization_pct, 1)}%`, "Borrow-utilization style proxy"],
    [
      "Days to cover",
      formatNumber(summary.days_to_cover, 2),
      `Proxy using ${formatNumber(summary.average_daily_volume, 0)} average daily shares from a ${payload.request?.volume_lookback || 0}-tick window`,
    ],
    ["Avg tick volume", formatNumber(summary.average_tick_volume, 1), "Trailing average executed quantity per tick"],
    ["Avg daily volume", formatNumber(summary.average_daily_volume, 0), "Avg tick volume scaled by configured ticks/day"],
    ["Short crowding", `${formatNumber(summary.crowding_pct, 1)}%`, "Latent short crowding contribution"],
    ["Squeeze risk", `${formatNumber(summary.squeeze_risk_pct, 1)}%`, "Current short squeeze-risk proxy"],
    ["Borrow pressure", `${formatNumber(summary.borrow_pressure_pct, 1)}%`, "Holding-cost and fragility driven pressure"],
  ];
  document.getElementById("short-interest-table").innerHTML = rows.map(([label, value, detail]) => `
    <tr>
      <td>${escapeHtml(label)}</td>
      <td>${escapeHtml(String(value))}</td>
      <td>${escapeHtml(detail)}</td>
    </tr>
  `).join("");
}

function renderPrvPanel(analytics) {
  const payload = analytics?.prv;
  if (!payload?.series?.length) {
    document.getElementById("prv-summary-text").textContent = "No PRV analytics returned.";
    document.getElementById("prv-curve-summary").textContent = "No PRV curve returned.";
    document.getElementById("prv-history-caption").textContent = "Annualized realized vol, proxy forecast, and proxy premium over time.";
    renderTimeseriesPlot("prv-chart", [], [], { emptyLabel: "No PRV analytics returned." });
    renderCurvePlot("prv-curve-chart", [], { emptyLabel: "No PRV curve returned." });
    return;
  }

  const modelLabelMap = {
    proxy: "Proxy",
    parametric_surface: "Parametric Surface",
    event_mixture: "Event Mixture",
    flat: "Flat / Null",
  };
  const historyLabel = modelLabelMap[payload.history_model || "proxy"] || "Proxy";
  const comparisonModel = payload.comparison_model || payload.request?.comparison_model || "parametric_surface";
  const comparisonLabel = modelLabelMap[comparisonModel] || comparisonModel;
  document.getElementById("prv-history-caption").textContent =
    `History compares realized, PRV proxy, and an approximate ${comparisonLabel.toLowerCase()} forecast from stored tick history.`;

  renderTimeseriesPlot(
    "prv-chart",
    payload.series,
    [
      {
        label: "Realized vol %",
        color: "#79a7ff",
        getValue: (row) => row.realized_vol_pct,
      },
      {
        label: `${historyLabel} forecast %`,
        color: "#ff8f8f",
        getValue: (row) => row.forecast_vol_pct,
      },
      {
        label: `${comparisonLabel} forecast %`,
        color: "#2fbf71",
        dasharray: "2 4",
        getValue: (row) => row.comparison_forecast_vol_pct,
      },
      {
        label: `${historyLabel} premium %`,
        color: "#f7c86b",
        dasharray: "6 4",
        getValue: (row) => row.premium_vol_pct,
      },
    ],
    {
      yLabel: "Annualized vol %",
      yDigits: 2,
      includeZero: true,
      emptyLabel: "No PRV analytics returned.",
    },
  );

  renderCurvePlot(
    "prv-curve-chart",
    [
      {
        label: "PRV proxy %",
        color: "#ff8f8f",
        points: (payload.proxy_curve || payload.curve || []).map((row) => ({ x: Number(row.maturity_ticks), y: Number(row.forecast_vol_pct || 0) })),
      },
      {
        label: "Realized anchor %",
        color: "#79a7ff",
        dasharray: "6 4",
        points: (payload.proxy_curve || payload.curve || []).map((row) => ({ x: Number(row.maturity_ticks), y: Number(row.anchor_vol_pct || 0) })),
      },
      {
        label: `${comparisonLabel} ATM %`,
        color: "#2fbf71",
        width: 2.6,
        dasharray: "2 4",
        points: (payload.comparison_curve || []).map((row) => ({ x: Number(row.maturity_ticks), y: Number(row.forecast_vol_pct || 0) })),
      },
    ],
    {
      xLabel: "Maturity",
      xFormatter: (value) => `${Math.round(value)}t`,
      yFormatter: (value) => `${formatNumber(value, 2)}%`,
      yLabel: "Annualized vol %",
      includeZero: true,
      emptyLabel: "No PRV curve returned.",
    },
  );

  const summary = payload.summary || {};
  document.getElementById("prv-summary-text").textContent = [
    `${payload.asset_id} PRV`,
    `history ${historyLabel}`,
    `compare ${comparisonLabel}`,
    `analytics tick ${analytics.tick}`,
    `proxy ${formatNumber(summary.proxy_forecast_vol_pct, 2)}%`,
    `${comparisonLabel.toLowerCase()} ${formatNumber(summary.comparison_forecast_vol_pct, 2)}%`,
    `realized ${formatNumber(summary.realized_vol_pct, 2)}%`,
  ].join(" | ");
  document.getElementById("prv-curve-summary").textContent = [
    `mat ${formatNumber(summary.selected_maturity_ticks || payload.request?.summary_maturity_ticks || 21, 0)}t`,
    `realized ${formatNumber(summary.realized_vol_pct, 2)}%`,
    `proxy spread ${formatNumber(summary.proxy_premium_vol_pct, 2)}%`,
    `${comparisonLabel.toLowerCase()} spread ${formatNumber(summary.comparison_premium_vol_pct, 2)}%`,
    `lookback ${payload.request?.lookback || 0}t`,
    `${comparisonLabel.toLowerCase()} event ${formatNumber(summary.comparison_event_bump_pct, 2)}%`,
    `${comparisonLabel.toLowerCase()} stress ${formatNumber(summary.comparison_stress_premium_pct, 2)}%`,
  ].join(" | ");
}

function renderRatesPanel(analytics) {
  const payload = analytics?.rates;
  if (!payload?.curve?.length) {
    document.getElementById("rates-summary-text").textContent = "No rate analytics returned.";
    document.getElementById("rates-table").innerHTML = '<tr><td colspan="7">No rate analytics returned.</td></tr>';
    renderCurvePlot("rates-term-chart", [], { emptyLabel: "No rate analytics returned." });
    return;
  }

  renderCurvePlot(
    "rates-term-chart",
    [
      {
        label: "Risk-free %",
        color: "#79a7ff",
        points: payload.curve.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.risk_free_rate || 0) })),
      },
      {
        label: "Dividend %",
        color: "#2fbf71",
        points: payload.curve.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.dividend_yield || 0) })),
      },
      {
        label: "Borrow %",
        color: "#ff8f8f",
        points: payload.curve.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.borrow_rate || 0) })),
      },
      {
        label: "Funding %",
        color: "#f7c86b",
        dasharray: "6 4",
        points: payload.curve.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.funding_rate || 0) })),
      },
      {
        label: "Carry %",
        color: "#f4a259",
        dasharray: "2 4",
        points: payload.curve.map((row) => ({ x: Number(row.maturity_ticks), y: 100 * Number(row.carry_rate || 0) })),
      },
    ],
    {
      xLabel: "Maturity",
      xFormatter: (value) => `${Math.round(value)}t`,
      yFormatter: (value) => `${formatNumber(value, 2)}%`,
      yLabel: "Rate %",
      emptyLabel: "No rate analytics returned.",
    },
  );

  const summary = payload.summary || {};
  document.getElementById("rates-summary-text").textContent = [
    `${payload.asset_id} term stack`,
    `analytics tick ${analytics.tick}`,
    `rf ${formatNumber(100 * (summary.risk_free_rate || 0), 2)}%`,
    `borrow ${formatNumber(100 * (summary.borrow_rate || 0), 2)}%`,
    `carry ${formatNumber(100 * (summary.carry_rate || 0), 2)}%`,
  ].join(" | ");

  document.getElementById("rates-table").innerHTML = payload.curve.map((row) => `
    <tr>
      <td>${Math.round(row.maturity_ticks)}t</td>
      <td>${formatNumber(100 * row.risk_free_rate, 2)}%</td>
      <td>${formatNumber(100 * row.dividend_yield, 2)}%</td>
      <td>${formatNumber(100 * row.borrow_rate, 2)}%</td>
      <td>${formatNumber(100 * row.funding_rate, 2)}%</td>
      <td>${formatNumber(100 * row.carry_rate, 2)}%</td>
      <td>${formatNumber(100 * row.short_rebate_rate, 2)}%</td>
    </tr>
  `).join("");
}

function renderAnalyticsPanels(state) {
  const request = analyticsRequestShape(state);
  const analytics = stateStore.analytics.data;
  if (!analytics || analytics.asset_id !== request.assetId || analytics.request_key !== request.requestKey) {
    renderAnalyticsPlaceholder("Loading analytics.");
    return;
  }
  renderOptionsAnalyticsPanel(state, analytics);
  renderShortInterestPanel(analytics);
  renderPrvPanel(analytics);
  renderRatesPanel(analytics);
}

function renderPriceChart(state) {
  const node = selectedInspectionNode(state);
  const nodeId = node?.id || primaryAssetId(state);
  const svg = document.getElementById("price-chart");
  clearSvg(svg);

  const visible = getVisibleHistory(state);
  const history = visible.history;
  const viewport = visible.viewport;
  const plot = getChartPlot("price", svg);
  const { width, height } = plot;

  if (!history.length) {
    const label = svgElement("text", { x: width / 2, y: height / 2, fill: "#97a5b3", "font-size": 13, "text-anchor": "middle" });
    label.textContent = "No market history yet.";
    svg.appendChild(label);
    return;
  }

  if (node?.type !== "asset") {
    renderTimeseriesPlot(
      "price-chart",
      history,
      [{
        label: nodeLabel(node),
        color: "#79a7ff",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.current_value,
      }],
      {
        yLabel: "Value",
        yDigits: 2,
        emptyLabel: "No aggregate value history yet.",
      },
    );
    return;
  }

  const minTick = viewport.startTick;
  const maxTick = viewport.endTick;
  const latestTick = state.history?.length ? state.history[state.history.length - 1].tick : maxTick;
  const showOverlay = overlayEnabled();
  const overlayDepth = getDepthLevels();
  const selectedBook = inspectionBookView(state)?.book || null;
  const orderSessions = showOverlay
    ? inspectionOrderSessions(state).filter((session) => {
        const sessionEnd = session.end_tick ?? latestTick;
        return session.start_tick <= maxTick && sessionEnd >= minTick;
      })
    : [];
  const showCurrentBookLevels = showOverlay && viewport.showsLatest;
  const bookLevels = showCurrentBookLevels
    ? [
        ...(selectedBook?.bid_levels || []).slice(0, overlayDepth),
        ...(selectedBook?.ask_levels || []).slice(0, overlayDepth),
      ]
    : [];
  const overlayPrices = [];
  if (showOverlay) {
    bookLevels.forEach((level) => overlayPrices.push(level.price));
    orderSessions.forEach((session) => overlayPrices.push(session.price));
  }

  const assetRows = history
    .map((row) => ({ tick: row.tick, point: nodeHistoryPoint(row, nodeId) }))
    .filter((row) => row.point);
  const candlePrices = assetRows.flatMap(({ point }) => [point.open_price, point.high_price, point.low_price, point.close_price]);
  if (!candlePrices.length) {
    renderTimeseriesPlot(
      "price-chart",
      history,
      [{
        label: nodeLabel(node),
        color: "#79a7ff",
        getValue: (row) => nodeHistoryPoint(row, nodeId)?.current_value,
      }],
      {
        yLabel: "Price",
        yDigits: 2,
        emptyLabel: "No asset price history yet.",
      },
    );
    return;
  }
  const baseMin = Math.min(...candlePrices, ...overlayPrices);
  const baseMax = Math.max(...candlePrices, ...overlayPrices);
  const padding = Math.max(0.25, (baseMax - baseMin) * 0.08);
  const xScale = makeScale(minTick, maxTick, plot.left, plot.right);
  const yScale = makeScale(baseMin - padding, baseMax + padding, plot.bottom, plot.top);

  svg.appendChild(svgElement("rect", {
    x: plot.left,
    y: plot.top,
    width: plot.right - plot.left,
    height: plot.bottom - plot.top,
    fill: "#0d1117",
  }));

  const xTicks = getLinearTicks(minTick, maxTick, 6, true);
  const yTicks = getLinearTicks(baseMin - padding, baseMax + padding, 6);
  drawAxisLabels(svg, plot, xTicks, yTicks, xScale, yScale, (value) => String(value), (value) => formatNumber(value, 2), "Price");
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.bottom, x2: plot.right, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.top, x2: plot.left, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));

  if (showCurrentBookLevels) {
    const maxDepthQuantity = Math.max(1, ...bookLevels.map((level) => level.quantity || 0));
    const overlayWidth = Math.min(160, (plot.right - plot.left) * 0.24);
    bookLevels.forEach((level) => {
      const side = level.orders?.[0]?.side || "buy";
      const quantityRatio = Math.sqrt((level.quantity || 0) / maxDepthQuantity);
      const widthPx = Math.max(8, overlayWidth * quantityRatio);
      svg.appendChild(svgElement("rect", {
        x: plot.right - widthPx,
        y: yScale(level.price) - 4,
        width: widthPx,
        height: 8,
        fill: side === "buy" ? "#79a7ff" : "#f4a259",
        opacity: 0.18 + quantityRatio * 0.5,
        rx: 2,
      }));
    });
  }

  if (showOverlay && orderSessions.length) {
    const maxOrderQuantity = Math.max(
      1,
      ...orderSessions.map((session) => Math.max(session.quantity || 0, session.remaining_quantity || 0, 1))
    );

    orderSessions.forEach((session) => {
      const startTick = Math.max(minTick, session.start_tick);
      const endTick = Math.min(maxTick, session.end_tick ?? maxTick);
      if (endTick < minTick || startTick > maxTick) return;

      const quantityRatio = Math.sqrt(Math.max(session.quantity || 0, session.remaining_quantity || 0, 1) / maxOrderQuantity);
      const color = session.side === "buy" ? "#79a7ff" : "#f4a259";
      const isActive = session.end_tick === null || session.end_tick === undefined;
      svg.appendChild(svgElement("line", {
        x1: xScale(startTick),
        y1: yScale(session.price),
        x2: xScale(endTick),
        y2: yScale(session.price),
        stroke: color,
        "stroke-width": 1.1 + quantityRatio * 2.0,
        "stroke-linecap": "round",
        opacity: isActive ? 0.46 + quantityRatio * 0.28 : 0.18 + quantityRatio * 0.22,
      }));
    });
  }

  const candleWidth = Math.max(3, Math.min(14, ((plot.right - plot.left) / Math.max(history.length, 1)) * 0.68));
  assetRows.forEach(({ tick, point }) => {
    const x = xScale(tick);
    const candleColor = point.close_price >= point.open_price ? "#2fbf71" : "#e05252";
    svg.appendChild(svgElement("line", {
      x1: x,
      y1: yScale(point.high_price),
      x2: x,
      y2: yScale(point.low_price),
      stroke: candleColor,
      "stroke-width": 1.1,
    }));

    const openY = yScale(point.open_price);
    const closeY = yScale(point.close_price);
    const bodyY = Math.min(openY, closeY);
    const bodyHeight = Math.max(1.5, Math.abs(closeY - openY));
    svg.appendChild(svgElement("rect", {
      x: x - candleWidth / 2,
      y: bodyY,
      width: candleWidth,
      height: bodyHeight,
      fill: candleColor,
      opacity: 0.9,
      rx: 1,
    }));
  });
}

function renderVolumeChart(state) {
  const node = selectedInspectionNode(state);
  const nodeId = node?.id || primaryAssetId(state);
  const svg = document.getElementById("volume-chart");
  clearSvg(svg);

  const visible = getVisibleHistory(state);
  const history = visible.history;
  const viewport = visible.viewport;
  const plot = getChartPlot("volume", svg);
  const { width, height } = plot;

  if (!history.length) {
    const label = svgElement("text", { x: width / 2, y: height / 2, fill: "#97a5b3", "font-size": 13, "text-anchor": "middle" });
    label.textContent = "No volume history yet.";
    svg.appendChild(label);
    return;
  }

  const minTick = viewport.startTick;
  const maxTick = viewport.endTick;
  const maxVolume = Math.max(1, ...history.map((row) => nodeHistoryPoint(row, nodeId)?.volume || 0));
  const xScale = makeScale(minTick, maxTick, plot.left, plot.right);
  const yScale = makeScale(0, maxVolume, plot.bottom, plot.top);
  const xTicks = getLinearTicks(minTick, maxTick, 6, true);
  const yTicks = getLinearTicks(0, maxVolume, 5);

  svg.appendChild(svgElement("rect", {
    x: plot.left,
    y: plot.top,
    width: plot.right - plot.left,
    height: plot.bottom - plot.top,
    fill: "#0d1117",
  }));

  drawAxisLabels(svg, plot, xTicks, yTicks, xScale, yScale, (value) => String(value), (value) => formatNumber(value, 0), "Volume");
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.bottom, x2: plot.right, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));
  svg.appendChild(svgElement("line", { x1: plot.left, y1: plot.top, x2: plot.left, y2: plot.bottom, stroke: "#425363", "stroke-width": 1.2 }));

  const barWidth = Math.max(2, Math.min(12, ((plot.right - plot.left) / Math.max(history.length, 1)) * 0.72));
  history.forEach((row) => {
    const volume = nodeHistoryPoint(row, nodeId)?.volume || 0;
    const x = xScale(row.tick);
    const y = yScale(volume);
    svg.appendChild(svgElement("rect", {
      x: x - barWidth / 2,
      y,
      width: barWidth,
      height: Math.max(1, plot.bottom - y),
      fill: "#79a7ff",
      opacity: 0.8,
      rx: 1,
    }));
  });
}

function renderCharts(state) {
  renderPriceChart(state);
  renderVolumeChart(state);
  renderValidationCharts(state);
}

async function syncAnalytics(force = false) {
  const state = stateStore.state;
  if (!state) return;

  const request = analyticsRequestShape(state);
  const existing = stateStore.analytics.data;
  const currentTick = Number(state.tick || 0);
  const hasFreshData = existing
    && existing.request_key === request.requestKey
    && Number(existing.tick || 0) >= currentTick;

  if (!force && hasFreshData) {
    return;
  }
  if (stateStore.analytics.requestInFlight) {
    stateStore.analytics.pendingRefresh = true;
    return;
  }

  stateStore.analytics.requestInFlight = true;
  stateStore.analytics.requestKey = request.requestKey;
  stateStore.analytics.pendingRefresh = false;
  try {
    const payload = {
      request_key: request.requestKey,
      session_id: state.session_id ?? 0,
      history_limit: Math.max(180, state.history_window_limit || 0),
      asset_id: request.assetId,
      options: {
        model: request.options.model,
        maturities: request.options.maturities,
        strikes: request.options.strikes,
        rate: request.rates.base_rate,
        dividend_yield: request.rates.dividend_yield,
      },
      short_interest: request.shortInterest,
      prv: request.prv,
      rates: request.rates,
    };
    const analytics = await api("/api/analytics", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const latestState = stateStore.state;
    if (!latestState) return;
    const latestRequest = analyticsRequestShape(latestState);
    if (analytics.request_key !== latestRequest.requestKey) {
      return;
    }
    stateStore.analytics.data = analytics;
    renderAnalyticsPanels(latestState);
  } finally {
    stateStore.analytics.requestInFlight = false;
    if (stateStore.analytics.pendingRefresh) {
      stateStore.analytics.pendingRefresh = false;
      syncAnalytics().catch(() => {});
    }
  }
}

function renderState(state) {
  const normalized = normalizeState(state);
  stateStore.state = normalized;
  stateStore.config = normalized.config || stateStore.config;
  ensureInspectionView(normalized);
  renderValidationLab(normalized);
  renderSummary(normalized);
  renderPerformancePanel(normalized);
  renderHierarchy(normalized);
  renderHierarchyHealth(normalized);
  renderModifierDiagnostics(normalized);
  renderEventState(normalized);
  renderRuntimeControls(normalized);
  renderViewControls(normalized);
  renderBook(normalized);
  renderRecentOrders(normalized);
  renderTrades(normalized);
  renderWarnings(normalized);
  renderCharts(normalized);
  renderAnalyticsPanels(normalized);
  syncAnalytics().catch(() => {});
  scheduleStateSync();
}

async function syncState() {
  const state = await api("/api/state");
  renderState(state);
}

async function syncDelta() {
  if (stateStore.syncInFlight) return;
  if (!stateStore.state) {
    await syncState();
    return;
  }

  stateStore.syncInFlight = true;
  try {
    const params = new URLSearchParams({
      since_tick: String(stateStore.state.tick || 0),
    });
    const focusNodeId = selectedInspectionNodeId(stateStore.state);
    const focusAssetId = selectedInspectionAssetId(stateStore.state);
    if (focusNodeId) params.set("focus_node_id", focusNodeId);
    if (focusAssetId) params.set("focus_asset_id", focusAssetId);
    const requestedNodeIds = requestedHistoryNodeIds(stateStore.state);
    if (requestedNodeIds.length) {
      params.set("requested_node_ids", requestedNodeIds.join(","));
    }
    const delta = await api(`/api/delta?${params.toString()}`);
    const merged = mergeDeltaState(delta);
    if (merged) {
      renderState(merged);
    }
  } finally {
    stateStore.syncInFlight = false;
  }
}

function refreshFocusedDeltaIfRunning() {
  if (!stateStore.state) {
    return;
  }
  syncState().catch(() => {
    scheduleStateSync();
  });
}

function bindChartViewportInteractions(svgId, kind) {
  const svg = document.getElementById(svgId);

  svg.addEventListener("wheel", (event) => {
    const anchorTick = pointerTickFromEvent(event, svg, kind);
    if (anchorTick === null) return;
    event.preventDefault();
    zoomViewport(anchorTick, event.deltaY < 0 ? 0.82 : 1.22);
  }, { passive: false });

  svg.addEventListener("pointerdown", (event) => {
    const anchorTick = pointerTickFromEvent(event, svg, kind);
    if (anchorTick === null) return;
    stateStore.view.autoFollow = false;
    stateStore.view.drag = {
      pointerId: event.pointerId,
      kind,
      lastTick: anchorTick,
    };
    svg.classList.add("dragging");
    svg.setPointerCapture(event.pointerId);
  });

  svg.addEventListener("pointermove", (event) => {
    const drag = stateStore.view.drag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const currentTick = pointerTickFromEvent(event, svg, kind);
    if (currentTick === null) return;
    const deltaTicks = currentTick - drag.lastTick;
    if (Math.abs(deltaTicks) < 0.12) return;
    drag.lastTick = currentTick;
    panViewport(-deltaTicks);
  });

  const endDrag = (event) => {
    const drag = stateStore.view.drag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    stateStore.view.drag = null;
    svg.classList.remove("dragging");
    if (svg.hasPointerCapture(event.pointerId)) {
      svg.releasePointerCapture(event.pointerId);
    }
  };

  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointercancel", endDrag);
 }

async function resetSimulation(configOverride = null) {
  const config = configOverride ? deepClone(configOverride) : buildConfigFromForm();
  stateStore.config = config;
  stateStore.analytics.data = null;
  stateStore.analytics.requestKey = null;
  stateStore.analytics.pendingRefresh = false;
  stateStore.view.autoFollow = true;
  stateStore.view.startTick = null;
  stateStore.view.spanTicks = DEFAULT_VIEW_TICKS;
  const state = await api("/api/reset", {
    method: "POST",
    body: JSON.stringify(config),
  });
  renderState(state);
}

function currentPresetSnapshot() {
  const config = buildConfigFromForm();
  const inferredStartupHierarchy = inferStartupHierarchySelection(config);
  return {
    version: SAVED_PRESET_VERSION,
    savedAt: new Date().toISOString(),
    config,
    startupHierarchy: normalizeStartupHierarchySelection(
      stateStore.startupHierarchy || inferredStartupHierarchy,
      inferredStartupHierarchy,
    ),
    validationDebug: getValidationDebugControls(),
  };
}

async function savePreset() {
  writeSavedPreset(currentPresetSnapshot());
  updateSavedPresetButtonState();
  alert("Preset saved locally. Use Load Saved Preset to restore it.");
}

async function loadSavedPreset() {
  if (!stateStore.defaultConfig) {
    throw new Error("Default config is not loaded yet.");
  }

  const savedPreset = readSavedPreset();
  if (!savedPreset) {
    throw new Error("No saved preset is available.");
  }

  stateStore.startupHierarchy = savedPreset.startupHierarchy;
  populateValidationDebugControls(savedPreset.validationDebug || validationDebugValuesFromConfig(savedPreset.config));

  const config = mergeConfigWithDefaults(stateStore.defaultConfig, savedPreset.config);
  config.performance_tracking_enabled = Boolean(savedPreset.startupHierarchy?.performanceTrackingEnabled);
  populateForm(config);
  await resetSimulation(config);
}

async function resetToDefaults() {
  if (!stateStore.defaultConfig) {
    throw new Error("Default config is not loaded yet.");
  }

  populateValidationDebugControls(validationDebugValuesFromConfig(stateStore.defaultConfig));
  const startupSelection = await requestStartupHierarchySelection(STARTUP_HIERARCHY_DEFAULTS);
  stateStore.startupHierarchy = startupSelection;
  const config = buildBootConfig(
    stateStore.defaultConfig,
    startupSelection,
    getValidationDebugControls().asset_event_sensitivity,
  );
  populateForm(config);
  await resetSimulation(config);
}

async function stepSimulation(steps) {
  const state = await api("/api/step", {
    method: "POST",
    body: JSON.stringify({ steps }),
  });
  renderState(state);
}

async function startRealtime() {
  const state = await api("/api/runtime", {
    method: "POST",
    body: JSON.stringify({
      command: "start",
      ticks_per_second: getTicksPerSecond(),
    }),
  });
  renderState(state);
}

async function pauseRealtime() {
  const state = await api("/api/runtime", {
    method: "POST",
    body: JSON.stringify({ command: "pause" }),
  });
  renderState(state);
}

async function runRemaining() {
  const current = stateStore.state || await api("/api/state");
  const remaining = current.remaining_ticks ?? Math.max(0, (current.config?.n_ticks || 0) - current.tick);
  if (!remaining) {
    renderState(current);
    return;
  }
  await stepSimulation(remaining);
}

async function triggerPersistentControl(definitionId, nodeId) {
  const state = await api("/api/event-trigger", {
    method: "POST",
    body: JSON.stringify({
      definition_id: definitionId,
      node_id: nodeId,
    }),
  });
  renderState(state);
}

async function exportLogs() {
  const result = await api("/api/export", { method: "POST", body: "{}" });
  alert(`Logs exported to ${result.export_path}`);
}

async function loadScenarioPreset() {
  const scenario = getSelectedScenario();
  const config = deepClone(scenario.config);
  const scenarioNode = (config.hierarchy?.nodes || []).find((node) => node.id === (scenario.focusNodeId || scenario.focusAssetId));
  stateStore.validation.loadedScenarioId = scenario.id;
  stateStore.validation.lastRunScenarioId = null;
  stateStore.validation.lastRunTick = null;
  stateStore.validation.selectedAssetId = scenario.focusAssetId;
  stateStore.validation.selectedNodeId = scenario.focusNodeId;
  stateStore.inspection.scope = scenarioNode?.type || "asset";
  stateStore.inspection.nodeId = scenarioNode?.id || scenario.focusAssetId || null;
  stateStore.config = config;
  populateForm(config);
  stateStore.view.autoFollow = true;
  stateStore.view.startTick = null;
  stateStore.view.spanTicks = DEFAULT_VIEW_TICKS;
  const state = await api("/api/reset", {
    method: "POST",
    body: JSON.stringify(config),
  });
  renderState(state);
}

async function runScenarioPreset() {
  const scenario = getSelectedScenario();
  await loadScenarioPreset();
  if (scenario.runSteps > 0) {
    const state = await api("/api/step", {
      method: "POST",
      body: JSON.stringify({ steps: scenario.runSteps }),
    });
    stateStore.validation.lastRunScenarioId = scenario.id;
    stateStore.validation.lastRunTick = state.tick;
    renderState(state);
  }
}

async function stepScenarioWindow() {
  const scenario = getSelectedScenario();
  if (stateStore.validation.loadedScenarioId !== scenario.id) {
    await loadScenarioPreset();
  }
  const state = await api("/api/step", {
    method: "POST",
    body: JSON.stringify({ steps: scenario.runSteps }),
  });
  stateStore.validation.lastRunScenarioId = scenario.id;
  stateStore.validation.lastRunTick = state.tick;
  renderState(state);
}

async function handleAction(action) {
  try {
    await action();
  } catch (error) {
    alert(error.message);
  }
}

document.getElementById("start-btn").addEventListener("click", () => handleAction(startRealtime));
document.getElementById("pause-btn").addEventListener("click", () => handleAction(pauseRealtime));
document.getElementById("reset-btn").addEventListener("click", () => handleAction(resetSimulation));
document.getElementById("step-btn").addEventListener("click", () => handleAction(() => stepSimulation(1)));
document.getElementById("step10-btn").addEventListener("click", () => handleAction(() => stepSimulation(10)));
document.getElementById("run-btn").addEventListener("click", () => handleAction(runRemaining));
document.getElementById("export-btn").addEventListener("click", () => handleAction(exportLogs));
document.getElementById("save-preset-btn").addEventListener("click", () => handleAction(savePreset));
document.getElementById("load-preset-btn").addEventListener("click", () => handleAction(loadSavedPreset));
document.getElementById("reset-defaults-btn").addEventListener("click", () => handleAction(resetToDefaults));
document.getElementById("load-scenario-btn").addEventListener("click", () => handleAction(loadScenarioPreset));
document.getElementById("run-scenario-btn").addEventListener("click", () => handleAction(runScenarioPreset));
document.getElementById("step-scenario-btn").addEventListener("click", () => handleAction(stepScenarioWindow));
document.getElementById("book-depth").addEventListener("change", () => {
  if (stateStore.state) renderState(stateStore.state);
});
document.getElementById("overlay-toggle").addEventListener("change", () => {
  if (stateStore.state) renderCharts(stateStore.state);
});
document.getElementById("follow-view-btn").addEventListener("click", () => {
  stateStore.view.autoFollow = true;
  if (stateStore.state) {
    renderState(stateStore.state);
  }
});
document.getElementById("reset-view-btn").addEventListener("click", () => {
  resetViewport(true);
  if (stateStore.state) {
    renderState(stateStore.state);
  }
});
document.getElementById("ticks-per-second").addEventListener("change", () => {
  if (stateStore.state?.runtime?.is_running) {
    handleAction(startRealtime);
  } else {
    scheduleStateSync();
  }
});
document.getElementById("view-scope-select").addEventListener("change", (event) => {
  stateStore.inspection.scope = event.target.value;
  if (stateStore.state) {
    stateStore.inspection.nodeId = defaultInspectionNodeId(stateStore.state, stateStore.inspection.scope);
    syncValidationSelectionFromInspection(stateStore.state);
    renderState(stateStore.state);
    refreshFocusedDeltaIfRunning();
  }
});
document.getElementById("view-target-select").addEventListener("change", (event) => {
  if (stateStore.state) {
    const node = hierarchyNodeMap(stateStore.state).get(event.target.value);
    stateStore.inspection.scope = node?.type || stateStore.inspection.scope;
    stateStore.inspection.nodeId = event.target.value;
    syncValidationSelectionFromInspection(stateStore.state);
    renderState(stateStore.state);
    refreshFocusedDeltaIfRunning();
  }
});
document.getElementById("scenario-select").addEventListener("change", (event) => {
  stateStore.validation.scenarioId = event.target.value;
  if (stateStore.state) {
    renderValidationLab(stateStore.state);
  }
});
document.getElementById("focus-asset-select").addEventListener("change", (event) => {
  stateStore.validation.selectedAssetId = event.target.value;
  stateStore.validation.selectedNodeId = event.target.value;
  if (stateStore.state) {
    syncInspectionSelectionFromValidation(stateStore.state);
    renderState(stateStore.state);
    refreshFocusedDeltaIfRunning();
  }
});
document.getElementById("focus-node-select").addEventListener("change", (event) => {
  stateStore.validation.selectedNodeId = event.target.value;
  if (stateStore.state) {
    const node = hierarchyNodeMap(stateStore.state).get(event.target.value);
    stateStore.validation.selectedAssetId = node?.type === "asset"
      ? node.id
      : preferredDescendantAssetId(stateStore.state, event.target.value, stateStore.validation.selectedAssetId);
    syncInspectionSelectionFromValidation(stateStore.state);
    renderState(stateStore.state);
    refreshFocusedDeltaIfRunning();
  }
});

Object.keys(DISTRIBUTION_EDITORS).forEach((editorKey) => {
  const editor = getDistributionEditor(editorKey);
  document.getElementById(editor.selectId).addEventListener("change", () => {
    const currentValues = getDistributionFormValues(editorKey);
    renderDistributionInputs(editorKey, document.getElementById(editor.selectId).value, currentValues);
    renderDistributionPreview(editorKey);
  });
  document.getElementById(editor.containerId).addEventListener("input", () => {
    renderDistributionPreview(editorKey);
  });
});

form.elements.namedItem("buy_probability").addEventListener("input", () => {
  renderDistributionPreview("limitOffset");
  renderDistributionPreview("adaptiveOffset");
});

[
  "event-random-probability",
  "event-periodic-interval-mean",
  "event-periodic-interval-std",
  "event-periodic-lead-mean",
  "event-periodic-lead-std",
  "event-periodic-change-mean",
  "event-periodic-change-std",
  "event-random-change-mean",
  "event-random-change-std",
  "event-time-decay-coefficient",
  "event-time-decay-exponent",
  "event-squared-error-coefficient",
  "event-squared-error-exponent",
  "event-intercept",
  "event-no-effect-window-pct",
  "event-buy-prob-sensitivity",
  "event-offset-low-sensitivity",
  "event-offset-high-sensitivity",
  "event-offset-scale-sensitivity",
  "event-offset-shape-sensitivity",
  "event-offset-max-sensitivity",
].forEach((id) => {
  document.getElementById(id).addEventListener("input", () => {
    renderEventEquationPreview();
  });
});

[
  "debug-propagation-strength",
  "debug-event-sensitivity",
  "debug-feedback-strength",
  "debug-flow-skew-damping",
  "debug-feedback-damping",
  "debug-stability-vol-floor",
  "debug-stability-zscore-strength",
  "debug-bias-reversal-damping",
  "debug-persistent-unwind",
  "debug-hybrid-band-start",
  "debug-hybrid-band-growth",
  "debug-hybrid-pull-start",
  "debug-hybrid-pull-decay",
].forEach((id) => {
  document.getElementById(id).addEventListener("input", () => {
    if (stateStore.state) {
      renderValidationLab(stateStore.state);
    }
  });
});

[
  "options-model-select",
  "options-maturities-input",
  "options-strikes-input",
  "short-lookback-input",
  "short-volume-lookback-input",
  "short-base-pct-input",
  "short-max-pct-input",
  "short-float-shares-input",
  "short-ticks-per-day-input",
  "prv-model-select",
  "prv-lookback-input",
  "prv-vol-window-input",
  "prv-ticks-per-day-input",
  "prv-maturities-input",
  "prv-reversion-ticks-input",
  "rates-base-rate-input",
  "rates-dividend-yield-input",
  "rates-borrow-base-spread-input",
  "rates-borrow-stress-weight-input",
  "rates-borrow-crowding-weight-input",
  "rates-term-slope-input",
].forEach((id) => {
  document.getElementById(id).addEventListener("change", () => {
    if (stateStore.state) {
      stateStore.analytics.data = null;
      renderAnalyticsPanels(stateStore.state);
      syncAnalytics(true).catch(() => {});
    }
  });
});

document.getElementById("options-smile-metric-select").addEventListener("change", () => {
  if (stateStore.state) {
    renderAnalyticsPanels(stateStore.state);
  }
});

document.getElementById("options-smile-maturity-select").addEventListener("change", () => {
  if (stateStore.state) {
    renderAnalyticsPanels(stateStore.state);
  }
});

bindChartViewportInteractions("price-chart", "price");
bindChartViewportInteractions("volume-chart", "volume");

(async function init() {
  try {
    const defaults = await api("/api/default-config");
    stateStore.defaultConfig = deepClone(defaults);
    updateSavedPresetButtonState();
    populateValidationDebugControls(validationDebugValuesFromConfig(defaults));

    stateStore.startupHierarchy = normalizeStartupHierarchySelection(
      STARTUP_HIERARCHY_DEFAULTS,
      STARTUP_HIERARCHY_DEFAULTS,
    );
    const launchConfig = buildBootConfig(
      defaults,
      stateStore.startupHierarchy,
      getValidationDebugControls().asset_event_sensitivity,
    );

    populateForm(launchConfig);
    await resetSimulation(launchConfig);
  } catch (error) {
    alert(error.message);
  }
})();
