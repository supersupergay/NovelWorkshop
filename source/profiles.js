function buildProfiles() {
  const temperatureRange = {writer:"0.7–1.0", reviewer:"0.1–0.3", commentator:"0.4–0.7"};
  for (const [role, title] of Object.entries(roles)) {
    const section = el("section", undefined, "profile");
    const glyph = {writer:"feather", reviewer:"review", commentator:"mail"}[role];
    section.innerHTML = `<div id="${role}-profile-off" class="profile-off" hidden>
      <span class="feature-icon"><svg class="icon" aria-hidden="true"><use href="#i-${glyph}"></use></svg></span><strong>${title}</strong><span>未启用，可在 AI 功能中开启。</span>
      <button id="${role}-enable" class="quiet">前往 AI 功能</button></div>
      <details id="${role}-profile-editor">
        <summary class="profile-summary"><span class="feature-icon"><svg class="icon" aria-hidden="true"><use href="#i-${glyph}"></use></svg></span>
          <span class="profile-identity"><strong>${title}模型</strong><small id="${role}-summary"></small></span>
          <span id="${role}-connection" class="badge"></span><span class="edit-label">编辑</span>
          <svg class="icon" aria-hidden="true"><use href="#i-chev"></use></svg></summary>
        <div class="profile-fields">
          <label>服务商<select id="${role}-provider"></select></label>
          <label>模型 ID<input id="${role}-model" autocomplete="off"></label>
          <div class="key-field"><label>API 密钥<input id="${role}-key" type="password" autocomplete="off" placeholder="填写服务商密钥"></label>
            <button id="${role}-toggle-key" aria-pressed="false">显示密钥</button></div>
          <p class="hint endpoint" id="${role}-key-state"></p>
          <details id="${role}-advanced" class="advanced-profile">
            <summary class="section-summary"><svg class="icon" aria-hidden="true"><use href="#i-settings"></use></svg>高级<svg class="icon" aria-hidden="true"><use href="#i-chev"></use></svg></summary>
            <div class="advanced-fields">
              <div class="model-lookup"><label>服务商模型列表<select id="${role}-models"><option value="">先获取模型列表，或手动填写模型 ID</option></select></label>
                <button id="${role}-fetch">获取模型列表</button></div>
              <label>API 地址（自定义项填写完整请求地址）<input id="${role}-base" type="url" spellcheck="false" autocomplete="off"></label>
              <label id="${role}-protocol-label" hidden>完整地址的接口协议<select id="${role}-protocol"><option value="chat">OpenAI Chat Completions</option><option value="responses">OpenAI Responses</option><option value="messages">Anthropic Messages</option></select></label>
              ${role === "writer" ? '<label>预计输入额度（字符）<input id="writer-limit" type="number" min="1024" max="1000000"></label>' : role === "reviewer" ? '<label>预计输入额度（字符）<input id="reviewer-limit" type="number" min="1024" max="1000000" placeholder="留空沿用创作助手额度"></label>' : ""}
              <label>最大输出 token<input type="number" min="1" id="${role}-max_tokens" placeholder="接口默认值"></label>
              <label>温度（越低越稳定，越高越多样。留空用模型默认值，建议 ${temperatureRange[role]}）<input type="number" min="0" max="2" step="0.1" id="${role}-temperature" placeholder="接口默认值"></label>
              <label><input type="checkbox" id="${role}-proxy">允许系统代理访问公网 API</label>
              <label id="${role}-remember-label"><input type="checkbox" id="${role}-remember">在此 Windows 账户记住密钥</label>
              <p class="hint endpoint" id="${role}-destination"></p>
              <button id="${role}-clear" class="quiet">清除密钥</button>
            </div>
          </details>
          <div class="profile-actions"><button id="${role}-save">应用设置</button><button id="${role}-test" class="primary">应用并测试连接</button></div>
        </div>
      </details>`;
    $("profiles").append(section);
    const priority = ["custom_endpoint","mimo","deepseek","qwen","kimi","glm","ark","minimax","siliconflow","ollama","lmstudio",
      "custom_chat","custom_responses","custom_messages"];
    const presets = Object.entries(state.providers).sort(([a], [b]) =>
      (priority.includes(a) ? priority.indexOf(a) : 100) - (priority.includes(b) ? priority.indexOf(b) : 100));
    for (const [id, preset] of presets) {
      const option = el("option", preset.label);
      option.value = id;
      $(role + "-provider").append(option);
    }
    $(role + "-enable").onclick = () => selectSettings("ai-settings");
    $(role + "-toggle-key").onclick = () => setKeyVisibility(role, $(role + "-key").type === "password");
    $(role + "-profile-editor").ontoggle = () => {
      if (!$(role + "-profile-editor").open) setKeyVisibility(role, false);
    };
    paintProfile(role, state.settings[role]);
    section.oninput = () => {
      connectionStatus(role,"待应用");
      paintProfileSummary(role, profileInput(role));
    };
    $(role + "-provider").onchange = () => {
      hiddenQuery.delete(role);
      const preset = state.providers[$(role + "-provider").value];
      $(role + "-protocol").value = preset.suffix === "/responses" ? "responses" : preset.suffix === "/messages" ? "messages" : "chat";
      $(role + "-base").value = preset.base;
      $(role + "-model").value = preset.model;
      for (const field of ["temperature","max_tokens"]) $(role + "-" + field).value = "";
      $(role + "-key").value = "";
      setKeyVisibility(role, false);
      if ($(role + "-provider").value === "custom_endpoint") $(role + "-advanced").open = true;
      clearModels(role);
      showDestination(role);
      $(role + "-key-state").textContent = "请填入此服务商的模型 ID 和密钥，再应用设置。";
    };
    $(role + "-base").oninput = () => {
      hiddenQuery.delete(role);
      const key = $(role + "-key");
      if (key.value) key.value = "";
      clearModels(role);
      showDestination(role);
      $(role + "-key-state").textContent = "修改地址后，请为新地址重新填写密钥。";
    };
    $(role + "-key").oninput = () => clearModels(role);
    $(role + "-models").onchange = () => {
      if ($(role + "-models").value) $(role + "-model").value = $(role + "-models").value;
    };
    $(role + "-fetch").onclick = () => task("直接向" + title + "服务商获取模型列表……", async () => {
      clearModels(role);
      const result = await action("list-models", {role, ...profileInput(role), key:$(role + "-key").value});
      const select = $(role + "-models");
      select.options[0].textContent = result.models.length ? "请选择模型" : "列表为空，可手动填写模型 ID";
      for (const model of result.models) {
        const option = el("option", model.name === model.id ? model.id : model.name + " · " + model.id);
        option.value = model.id;
        select.append(option);
      }
      if (result.models.some(model => model.id === $(role + "-model").value)) select.value = $(role + "-model").value;
      status("已获取 " + result.models.length + " 个模型，请选择后应用设置。" +
        (result.truncated ? "当前显示部分模型，其他模型可手动填写。" : "") +
        " 请选择支持文本对话的模型。");
    });
    $(role + "-save").onclick = () => task("应用" + title + "设置……", async () => {
      const profile = await action("settings", {role, ...profileInput(role), key:$(role + "-key").value});
      paintProfile(role, profile);
      status(title + "设置已应用。");
    });
    $(role + "-test").onclick = () => task("测试" + title + "连接……", async () => {
      const profile = await action("settings", {role, ...profileInput(role), key:$(role + "-key").value});
      paintProfile(role, profile);
      status("正在测试 " + profile.base.split("?")[0] + state.providers[profile.provider].suffix);
      connectionStatus(role,"测试中");
      let result;
      try {
        result = await action("test-provider", {role});
        connectionStatus(role,"已连接");
      } catch (error) {
        connectionStatus(role,"测试失败");
        throw error;
      }
      status(title + "连接成功。实际请求地址：" + result.endpoint);
    });
    $(role + "-clear").onclick = () => task("清除" + title + "密钥……", async () => {
      requireAppliedProfiles([role], true);
      const profile = await action("clear-key", {role});
      paintProfile(role, profile);
      status(title + "密钥已清除。");
    });
  }
}
function showDestination(role) {
  const profile = profileInput(role);
  const preset = state.providers[profile.provider];
  $(role + "-protocol-label").hidden = profile.provider !== "custom_endpoint";
  let base = profile.provider === "custom_endpoint" ? profile.base : (profile.base || preset.base).replace(/\/+$/, "");
  $(role + "-model").placeholder = profile.provider === "custom_endpoint" ? "填写此接口要求的模型 ID" :
    "填写模型 ID，或在高级中获取模型列表";
  const suffix = preset.suffix;
  const endpoint = base.endsWith(suffix) ? base : base + suffix;
  $(role + "-destination").textContent = "当前填写的请求目标：" + endpoint.split("?")[0] +
    (profile.provider === "custom_endpoint" ? "。完整地址原样请求，支持公网、内网域名和本机 HTTP/HTTPS。请手动填写模型 ID；无鉴权服务可留空密钥。" : "。仅向此地址发送，不跟随重定向。");
}
function clearModels(role) {
  const option = el("option", "先获取模型列表，或手动填写模型 ID");
  option.value = "";
  $(role + "-models").replaceChildren(option);
}
const hiddenQuery = new Set();
function profileInput(role) {
  const limit = role === "commentator" ? "" : $(role + "-limit").value;
  return {protected_query:hiddenQuery.has(role), provider:$(role + "-provider").value, base:$(role + "-base").value.trim(),
    max_tokens:$(role+"-max_tokens").value ? Number($(role+"-max_tokens").value) : null,
    temperature:$(role+"-temperature").value ? Number($(role+"-temperature").value) : null,
    proxy:$(role+"-proxy").checked, remember:$(role+"-remember").checked,
    model:$(role + "-model").value.trim(), ...(role === "writer" || limit ? {input_limit:Number(limit)} : {}), protocol:$(role + "-protocol").value};
}
function setKeyVisibility(role, visible) {
  $(role + "-key").type = visible ? "text" : "password";
  const button = $(role + "-toggle-key");
  button.textContent = visible ? "隐藏密钥" : "显示密钥";
  button.setAttribute("aria-pressed", String(visible));
}
function paintProfileSummary(role, profile) {
  $(role + "-summary").textContent = [state.providers[profile.provider]?.label, profile.model].filter(Boolean).join(" · ");
}
function connectionStatus(role, message) {
  const badge = $(role + "-connection");
  badge.textContent = message;
  badge.className = "badge" + (message === "测试失败" ? " warn" : message === "已连接" ? " ok" : " neutral");
}
function paintProfile(role, profile) {
  if (role === "reviewer") $("reviewer-limit").value = profile.input_limit ?? "";
  connectionStatus(role, profile.configured ? "待测试" : "未配置");
  if (role === "writer") {
    profile.input_limit ??= 52000;
    $("writer-limit").value = profile.input_limit;
    $("chat-model").textContent = profile.model || "尚未配置创作助手";
  }
  for (const field of ["temperature","max_tokens"]) $(role + "-" + field).value = profile[field] ?? "";
  for (const field of ["remember","proxy"]) $(role + "-" + field).checked = Boolean(profile[field]);
  $(role + "-remember-label").hidden = !profile.can_remember;
  profile.protected_query ??= false;
  if (profile.protected_query) hiddenQuery.add(role);
  else hiddenQuery.delete(role);
  applied[role] = profile;
  paintProfileSummary(role, profile);
  setKeyVisibility(role, false);
  for (const field of ["provider", "base", "model", "protocol"]) $(role + "-" + field).value = profile[field] ?? (field === "protocol" ? "chat" : "");
  $(role + "-key").value = "";
  const label = profile.key_unavailable ? "请重新填写此账户的密钥。" : profile.has_key ? "密钥已配置。" : profile.configured ? "本机地址无需密钥。" : "尚未配置密钥。";
  $(role + "-key-state").textContent = profile.query_unavailable ? "请重新填写包含鉴权参数的完整 API 地址。" :
    profile.protected_query ? "地址参数已隐藏。" + (profile.remember ? "已使用 Windows 账户加密保存。" : "重启后需重新填写完整地址。") : label;
  showDestination(role);
}
function profileChanged(role, ignoreKey = false) {
  const form = profileInput(role);
  return (role === "reviewer" && form.input_limit !== applied[role].input_limit) ||
    Object.entries(form).some(([field, value]) => value !== applied[role][field]) ||
    (!ignoreKey && Boolean($(role + "-key").value));
}
function requireAppliedProfiles(selected, ignoreKey = false) {
  for (const role of selected) {
    if (profileChanged(role, ignoreKey)) {
      openSettings("config");
      $(role + "-profile-editor").open = true;
      throw Error("请先应用" + roles[role] + "模型设置。");
    }
  }
}
