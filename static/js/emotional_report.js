(() => {
  const config = window.dashboardConfig || {};
  const NOTE_PREVIEW_LIMIT = 80;
  const state = {
    dimension: config.defaultDimension || "major",
    majorFilters: new Set(),
    minorFilters: new Set(),
    excluded: new Set(),
    page: 1,
    pageSize: config.defaultPageSize || 20,
    sortChain: [],
    activeSlice: null,
    chartData: [],
    roleExcludes: new Set(),
    intentExcludes: new Set(),
    emotionExcludes: new Set(),
  };

  const elements = {
    dimensionButtons: document.querySelectorAll(".dimension-btn"),
    majorFilterList: document.getElementById("major-filter-list"),
    minorFilterList: document.getElementById("minor-filter-list"),
    legendContainer: document.getElementById("chart-legend"),
    recordCount: document.getElementById("record-count"),
    activeSliceLabel: document.getElementById("active-slice-label"),
    pageSizeSelect: document.getElementById("page-size-select"),
    tableBody: document.querySelector("#data-table tbody"),
    tableHeaders: document.querySelectorAll("#data-table thead th.sortable"),
    paginationInfo: document.getElementById("pagination-info"),
    prevBtn: document.getElementById("prev-page"),
    nextBtn: document.getElementById("next-page"),
    clearButtons: document.querySelectorAll(".link-btn[data-clear]"),
    roleFilterList: document.getElementById("role-filter-list"),
    intentFilterList: document.getElementById("intent-filter-list"),
    emotionFilterList: document.getElementById("emotion-filter-list"),
  };

  if (elements.pageSizeSelect) {
    elements.pageSizeSelect.value = state.pageSize.toString();
  }

  const chartCtx = document.getElementById("needs-pie-chart").getContext("2d");
  const colorPalette = [
    "#2563EB",
    "#F97316",
    "#22C55E",
    "#A855F7",
    "#EC4899",
    "#14B8A6",
    "#F59E0B",
    "#94A3B8",
    "#0EA5E9",
    "#F472B6",
  ];
  const labelColorCache = new Map();
  const pieChart = new Chart(chartCtx, {
    type: "pie",
    data: {
      labels: [],
      datasets: [
        {
          data: [],
          backgroundColor: colorPalette,
          borderWidth: 1,
          borderColor: "#fff",
          hoverOffset: 12,
          offset: (ctx) => {
            const label = ctx.chart.data.labels[ctx.dataIndex];
            return label === state.activeSlice ? 16 : 0;
          },
        },
      ],
    },
    options: {
      responsive: true,
      plugins: {
        legend: {
          display: false,
        },
        tooltip: {
          callbacks: {
            label: (context) => {
              const label = context.label || "";
              const value = context.parsed || 0;
              const meta = context.chart.getDatasetMeta(context.datasetIndex);
              const total = meta && meta.total ? meta.total : value || 1;
              const percentage = total ? ((value / total) * 100).toFixed(1) : 0;
              return `${label}: ${value} (${percentage}%)`;
            },
          },
        },
      },
      onClick: (_event, elementsList) => {
        if (!elementsList.length) {
          setActiveSlice(null);
          return;
        }
        const { index } = elementsList[0];
        const label = pieChart.data.labels[index];
        const newValue = label === state.activeSlice ? null : label;
        setActiveSlice(newValue);
      },
    },
  });

  function colorForLabel(label) {
    if (!label) {
      return colorPalette[0];
    }
    if (labelColorCache.has(label)) {
      return labelColorCache.get(label);
    }
    let hash = 0;
    for (let i = 0; i < label.length; i += 1) {
      hash = (hash * 31 + label.charCodeAt(i)) >>> 0;
    }
    const hue = hash % 360;
    const saturation = 55 + (hash % 20);
    const lightness = 45 + (hash % 10);
    const color = `hsl(${hue}, ${saturation}%, ${lightness}%)`;
    labelColorCache.set(label, color);
    return color;
  }

  function getSliceColor(label) {
    return colorForLabel(label);
  }

  function buildQueryParams({
    includePagination = false,
    includeSort = false,
    includeSlice = true,
  } = {}) {
    const params = new URLSearchParams();
    params.set("dimension", state.dimension);
    state.majorFilters.forEach((value) => params.append("major_filters", value));
    state.minorFilters.forEach((value) => params.append("minor_filters", value));
    state.excluded.forEach((value) => params.append("excluded", value));
    if (includeSlice && state.activeSlice) {
      params.set("dimension_value", state.activeSlice);
    }
    state.roleExcludes.forEach((value) => params.append("role_excluded", value));
    state.intentExcludes.forEach((value) => params.append("intent_excluded", value));
    state.emotionExcludes.forEach((value) => params.append("emotion_excluded", value));
    if (includePagination) {
      params.set("page", state.page.toString());
      params.set("page_size", state.pageSize.toString());
    }
    if (includeSort && state.sortChain.length) {
      state.sortChain.forEach((item) => {
        params.append("sort", `${item.key}:${item.dir}`);
      });
    }
    return params;
  }

  function highlightDimensionButton() {
    elements.dimensionButtons.forEach((btn) => {
      const dimension = btn.dataset.dimension;
      btn.classList.toggle("active", dimension === state.dimension);
    });
  }

  function renderChips(container, options, selectedSet, dimensionKey) {
    if (!container) return;
    container.innerHTML = "";
    if (!options.length) {
      container.innerHTML = '<span class="muted">暂无数据</span>';
      return;
    }
    options.forEach((option) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "chip";
      if (selectedSet.has(option.label)) {
        button.classList.add("active");
      }
      button.dataset.label = option.label;
      button.dataset.dimension = dimensionKey;
      button.innerHTML = `
        <span>${option.label}</span>
        <span class="count">${option.value}</span>
      `;
      button.addEventListener("click", () => toggleFilter(option.label, dimensionKey));
      container.appendChild(button);
    });
  }

  function renderLegend(legend) {
    if (!elements.legendContainer) return;
    elements.legendContainer.innerHTML = "";
    if (!legend.length) {
      elements.legendContainer.innerHTML = '<p class="muted">暂无标签</p>';
      return;
    }
    legend.forEach((item, index) => {
      const wrapper = document.createElement("div");
      wrapper.className = "legend-item";
      if (item.excluded) {
        wrapper.classList.add("excluded");
      }
      const checkboxId = `legend-exclude-${index}`;
      const color = getSliceColor(item.label);
      wrapper.innerHTML = `
        <input type="checkbox" id="${checkboxId}" ${item.excluded ? "checked" : ""} />
        <label for="${checkboxId}">
          <span class="legend-info">
            <span class="color-dot" style="background-color:${color};"></span>
            <span>${item.label}</span>
          </span>
          <span>${item.value}</span>
        </label>
      `;
      const checkbox = wrapper.querySelector("input");
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) {
          state.excluded.add(item.label);
          if (state.activeSlice === item.label) {
            setActiveSlice(null);
          }
        } else {
          state.excluded.delete(item.label);
        }
        loadChartData();
      });
      elements.legendContainer.appendChild(wrapper);
    });
  }

  function toggleFilter(label, dimensionKey) {
    const targetSet = dimensionKey === "major" ? state.majorFilters : state.minorFilters;
    if (targetSet.has(label)) {
      targetSet.delete(label);
    } else {
      targetSet.add(label);
    }
    state.page = 1;
    setActiveSlice(null);
    Promise.all([loadChartData(), loadRecords()]);
  }

  function setActiveSlice(label) {
    state.activeSlice = label;
    state.page = 1;
    if (label) {
      elements.activeSliceLabel.textContent = `当前选中：${label}`;
    } else {
      elements.activeSliceLabel.textContent = "";
    }
    loadRecords();
    pieChart.update();
  }

  async function loadChartData() {
    try {
      const params = buildQueryParams({ includeSlice: false });
      const response = await fetch(`/api/pie-data?${params.toString()}`);
      if (!response.ok) {
        throw new Error("获取饼图数据失败");
      }
      const data = await response.json();
      if (Array.isArray(data.excluded)) {
        state.excluded = new Set(data.excluded);
      }
      state.chartData = data.slices || [];
      elements.recordCount.textContent = `统计记录：${data.total_records || 0}`;
      const labels = state.chartData.map((item) => item.label);
      const values = state.chartData.map((item) => item.value);
      pieChart.data.labels = labels;
      pieChart.data.datasets[0].data = values.length ? values : [1];
      pieChart.data.datasets[0].backgroundColor = labels.map((label) =>
        colorForLabel(label)
      );
      pieChart.update();

      const majorOptions = (data.dimension_options && data.dimension_options.major) || [];
      const minorOptions = (data.dimension_options && data.dimension_options.minor) || [];
      renderChips(elements.majorFilterList, majorOptions, state.majorFilters, "major");
      renderChips(elements.minorFilterList, minorOptions, state.minorFilters, "minor");
      const legend = (data.legend || []).map((item) => ({
        ...item,
        excluded: state.excluded.has(item.label),
      }));
      renderLegend(legend);
      const metaFilters = data.meta_filters || {};
      renderMetaFilterList(
        elements.roleFilterList,
        metaFilters.roles,
        "roleExcludes"
      );
      renderMetaFilterList(
        elements.intentFilterList,
        metaFilters.intents,
        "intentExcludes"
      );
      renderMetaFilterList(
        elements.emotionFilterList,
        metaFilters.emotions,
        "emotionExcludes"
      );
    } catch (error) {
      console.error(error);
    }
  }

  function renderTable(records) {
    if (!elements.tableBody) return;
    elements.tableBody.innerHTML = "";
    if (!records.length) {
      elements.tableBody.innerHTML =
        '<tr><td colspan="7" class="empty-row">暂无数据</td></tr>';
      return;
    }
    const fragment = document.createDocumentFragment();
    records.forEach((row) => {
      const tr = document.createElement("tr");
      const parentContent = row.parent_content || "-";
      const fullNoteTextRaw = [row.note_title, row.note_description]
        .filter((value) => value && value.trim())
        .join(" | ") || "无更多信息";
      const truncatedNoteText = truncateText(fullNoteTextRaw, NOTE_PREVIEW_LIMIT);
      const noteTooltip = escapeAttr(fullNoteTextRaw);
      const noteDisplay = escapeHtml(truncatedNoteText || fullNoteTextRaw);
      const noteLink = row.note_url
        ? `<a href="${escapeHtml(row.note_url)}" target="_blank" rel="noopener" class="note-info note-link" data-fulltext="${noteTooltip}">${noteDisplay}</a>`
        : `<span class="note-info" data-fulltext="${noteTooltip}">${noteDisplay}</span>`;
      const majorTags = renderTagList(row.major_labels);
      const minorTags = renderTagList(row.minor_labels);
      const metaInfo = renderMetaInfo(row);
      tr.innerHTML = `
        <td>${escapeHtml(row.content)}</td>
        <td>${escapeHtml(parentContent)}</td>
        <td>${noteLink}</td>
        <td>${majorTags}</td>
        <td>${minorTags}</td>
        <td>${metaInfo}</td>
        <td>${row.like_count ?? 0}</td>
      `;
      fragment.appendChild(tr);
    });
    elements.tableBody.appendChild(fragment);
  }

  function renderMetaFilterList(container, options, stateKey) {
    if (!container) return;
    if (!(state[stateKey] instanceof Set)) {
      state[stateKey] = new Set();
    }
    const normalized = Array.isArray(options) ? options.filter(Boolean) : [];
    const unique = Array.from(
      new Set([...normalized, ...Array.from(state[stateKey])])
    ).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" }));

    if (!unique.length) {
      container.innerHTML = '<p class="muted">暂无选项</p>';
      return;
    }

    container.innerHTML = "";
    unique.forEach((label, index) => {
      const checkboxId = `${stateKey}-${index}-${slugify(label)}`;
      const wrapper = document.createElement("label");
      wrapper.className = "meta-filter-item";
      if (state[stateKey].has(label)) {
        wrapper.classList.add("excluded");
      }
      wrapper.innerHTML = `
        <input type="checkbox" id="${checkboxId}" ${
        state[stateKey].has(label) ? "checked" : ""
      } />
        <span class="meta-filter-text">${escapeHtml(label)}</span>
      `;
      const checkbox = wrapper.querySelector("input");
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) {
          state[stateKey].add(label);
        } else {
          state[stateKey].delete(label);
        }
        wrapper.classList.toggle("excluded", checkbox.checked);
        state.page = 1;
        Promise.all([loadChartData(), loadRecords()]);
      });
      container.appendChild(wrapper);
    });
  }

  function renderTagList(list) {
    const normalized = Array.isArray(list) ? list : [];
    if (!normalized.length) {
      return '<span class="muted">-</span>';
    }
    return `<div class="tag-list">${normalized
      .map((tag) => `<span class="tag-badge">${escapeHtml(tag)}</span>`)
      .join("")}</div>`;
  }

  function renderMetaInfo(row) {
    const role = escapeHtml(row.user_role || "Unknown");
    const emotion = escapeHtml(row.emotion || "Unknown");
    const intent = escapeHtml(row.intent || "Unknown");
    return `
      <div class="meta-info">
        <span class="meta-pill">身份：${role}</span>
        <span class="meta-pill">情绪：${emotion}</span>
        <span class="meta-pill">目的：${intent}</span>
      </div>
    `;
  }

  function truncateText(text, maxLength = NOTE_PREVIEW_LIMIT) {
    if (!text) return "";
    if (text.length <= maxLength) {
      return text;
    }
    return `${text.slice(0, Math.max(0, maxLength - 1))}…`;
  }

  function escapeHtml(text) {
    if (text === null || text === undefined) return "";
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function escapeAttr(text) {
    if (text === null || text === undefined) return "";
    return String(text)
      .replace(/\r?\n/g, " ")
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function slugify(text) {
    return String(text)
      .toLowerCase()
      .replace(/\s+/g, "-")
      .replace(/[^a-z0-9-]/g, "")
      .substring(0, 40);
  }

  function updatePagination(total, totalPages) {
    const displayTotalPages = Math.max(totalPages, 1);
    if (elements.paginationInfo) {
      elements.paginationInfo.textContent = `第 ${state.page} / ${displayTotalPages} 页，共 ${total} 条`;
    }
    if (elements.prevBtn) {
      elements.prevBtn.disabled = state.page <= 1;
    }
    if (elements.nextBtn) {
      elements.nextBtn.disabled = state.page >= totalPages;
    }
  }

  function updateSortIndicators() {
    elements.tableHeaders.forEach((th) => {
      const key = th.dataset.sortKey;
      const indicator = th.querySelector(".sort-order");
      const index = state.sortChain.findIndex((item) => item.key === key);
      if (index === -1) {
        th.classList.remove("active", "asc", "desc");
        if (indicator) {
          indicator.textContent = "";
        }
        return;
      }
      const entry = state.sortChain[index];
      th.classList.add("active");
      th.classList.toggle("asc", entry.dir === "ASC");
      th.classList.toggle("desc", entry.dir === "DESC");
      if (indicator) {
        indicator.textContent = index + 1;
      }
    });
  }

  async function loadRecords() {
    try {
      const params = buildQueryParams({ includePagination: true, includeSort: true });
      const response = await fetch(`/api/records?${params.toString()}`);
      if (!response.ok) {
        throw new Error("获取表格数据失败");
      }
      const data = await response.json();
      renderTable(data.records || []);
      updatePagination(data.total || 0, data.total_pages || 1);
    } catch (error) {
      console.error(error);
    }
  }

  function toggleSortChain(key) {
    if (!key) return;
    const index = state.sortChain.findIndex((item) => item.key === key);
    if (index === -1) {
      state.sortChain.push({ key, dir: "DESC" });
    } else if (state.sortChain[index].dir === "DESC") {
      state.sortChain[index].dir = "ASC";
    } else {
      state.sortChain.splice(index, 1);
    }
    state.page = 1;
    updateSortIndicators();
    loadRecords();
  }

  function attachEvents() {
    elements.dimensionButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetDimension = btn.dataset.dimension;
        if (state.dimension === targetDimension) {
          state.dimension = targetDimension;
        } else {
          state.dimension = targetDimension;
          state.page = 1;
          setActiveSlice(null);
          highlightDimensionButton();
          Promise.all([loadChartData(), loadRecords()]);
        }
      });
    });

    if (elements.pageSizeSelect) {
      elements.pageSizeSelect.addEventListener("change", () => {
        const value = parseInt(elements.pageSizeSelect.value, 10);
        const maxPageSize = config.maxPageSize || 200;
        state.pageSize = Math.max(1, Math.min(value, maxPageSize));
        state.page = 1;
        loadRecords();
      });
    }

    if (elements.prevBtn) {
      elements.prevBtn.addEventListener("click", () => {
        if (state.page > 1) {
          state.page -= 1;
          loadRecords();
        }
      });
    }
    if (elements.nextBtn) {
      elements.nextBtn.addEventListener("click", () => {
        state.page += 1;
        loadRecords();
      });
    }

    elements.tableHeaders.forEach((th) => {
      th.addEventListener("click", () => {
        toggleSortChain(th.dataset.sortKey);
      });
    });

    elements.clearButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const dimension = btn.dataset.clear;
        if (dimension === "major") {
          state.majorFilters.clear();
        } else if (dimension === "minor") {
          state.minorFilters.clear();
        }
        state.page = 1;
        setActiveSlice(null);
        Promise.all([loadChartData(), loadRecords()]);
      });
    });

  }

  function init() {
    highlightDimensionButton();
    updateSortIndicators();
    attachEvents();
    loadChartData();
    loadRecords();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
