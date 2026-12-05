const profilePanels = {};
function buildProfiles() {
  for (const [role, title] of Object.entries(roles)) {
    const section = el("section", undefined, "profile");
    section.innerHTML = `<div class="connection"><h3>${title}模型</h3><span id="${role}-connection" class="badge"></span></div>
      <label>服务商<select id="${role}-provider"></select></label>
      <label>服务商模型列表<select id="${role}-models"><option value="">先获取模型列表，或在下方手动填写</option></select></label>
      <label>模型 ID（可手动填写）<input id="${role}-model" autocomplete="off" placeholder="选择列表中的模型，或粘贴控制台的模型 ID"></label>
      ${role === "writer" ? '<label>预计输入额度（字符，按模型上下文调整）<input id="writer-limit" type="number" min="1024" max="1000000"></label>' : role === "reviewer" ? '<label>预计输入额度（字符）<input id="reviewer-limit" type="number" min="1024" max="1000000" placeholder="留空沿用写手额度"></label>' : ""}
      <label>最大输出 token（留空采用接口默认值）<input type="number" min="1" id="${role}-max_tokens"></label>
      <label>温度（可留空）<input type="number" min="0" max="2" step="0.1" id="${role}-temperature"></label>
      <label><input type="checkbox" id="${role}-proxy"> 允许系统代理访问公网 API</label>
      <label id="${role}-remember-label"><input type="checkbox" id="${role}-remember"> 在此 Windows 账户记住密钥</label>
      <label>API 地址（自定义项填写完整请求地址）<input id="${role}-base" type="url" spellcheck="false" autocomplete="off"></label>
      <label id="${role}-protocol-label" hidden>完整地址的接口协议<select id="${role}-protocol"><option value="chat">OpenAI Chat Completions</option><option value="responses">OpenAI Responses</option><option value="messages">Anthropic Messages</option></select></label>
      <label>API 密钥<input id="${role}-key" type="password" autocomplete="off" placeholder="填该服务商的密钥"></label>
      <p class="hint endpoint" id="${role}-destination"></p>
      <p class="hint endpoint" id="${role}-key-state"></p>
      <div class="actions"><button id="${role}-fetch">获取模型列表</button><button id="${role}-save">应用设置</button>
        <button id="${role}-test">应用并测试连接</button><button id="${role}-clear">清除密钥</button></div>`;
    profilePanels[role] = section;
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
    paintProfile(role, state.settings[role]);
    section.oninput = () => connectionStatus(role,"待应用");
    $(role + "-provider").onchange = () => {
      const preset = state.providers[$(role + "-provider").value];
      $(role + "-protocol").value = preset.suffix === "/responses" ? "responses" : preset.suffix === "/messages" ? "messages" : "chat";
      $(role + "-base").value = preset.base;
      $(role + "-model").value = preset.model;
      for (const field of ["temperature","max_tokens"]) $(role + "-" + field).value = "";
      $(role + "-remember").checked = false;
      $(role + "-key").value = "";
      clearModels(role);
      showDestination(role);
      $(role + "-key-state").textContent = "请填入此服务商的模型 ID 和密钥，再应用设置。";
    };
    $(role + "-base").oninput = () => {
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
        connectionStatus(role,"连接失败");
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
    ["lmstudio","ollama"].includes(profile.provider) ? "启动本地模型服务，然后获取模型列表" : "填写密钥后获取模型列表，或粘贴控制台的模型 ID";
  const suffix = preset.suffix;
  const endpoint = base.endsWith(suffix) ? base : base + suffix;
  $(role + "-destination").textContent = "当前填写的请求目标：" + endpoint.split("?")[0] +
    (profile.provider === "custom_endpoint" ? "。完整地址原样请求，支持公网、内网域名和本机 HTTP/HTTPS。请手动填写模型 ID；无鉴权服务可留空密钥。" : "。仅向此地址发送，不跟随重定向。");
}
function clearModels(role) {
  const option = el("option", "先获取模型列表，或在下方手动填写");
  option.value = "";
  $(role + "-models").replaceChildren(option);
}
function profileInput(role) {
  const limit = role === "commentator" ? "" : $(role + "-limit").value;
  return {provider:$(role + "-provider").value, base:$(role + "-base").value.trim(),
    max_tokens:$(role+"-max_tokens").value ? Number($(role+"-max_tokens").value) : null,
    temperature:$(role+"-temperature").value ? Number($(role+"-temperature").value) : null,
    proxy:$(role+"-proxy").checked, remember:$(role+"-remember").checked,
    model:$(role + "-model").value.trim(), ...(role === "writer" || limit ? {input_limit:Number(limit)} : {}), protocol:$(role + "-protocol").value};
}
function connectionStatus(role, message) {
  const badge = $(role + "-connection");
  badge.textContent = message;
  badge.className = "badge" + (message === "连接失败" ? " warn" : "");
}
function paintProfile(role, profile) {
  if (role === "reviewer") $("reviewer-limit").value = profile.input_limit ?? "";
  connectionStatus(role, profile.configured ? "待测试" : "未配置");
  if (role === "writer") {
    profile.input_limit ??= 52000;
    $("writer-limit").value = profile.input_limit;
    $("chat-model").textContent = profile.model || "尚未配置写手";
  }
  for (const field of ["temperature","max_tokens"]) $(role + "-" + field).value = profile[field] ?? "";
  for (const field of ["remember","proxy"]) $(role + "-" + field).checked = Boolean(profile[field]);
  $(role + "-remember-label").hidden = !profile.can_remember;
  applied[role] = profile;
  for (const field of ["provider", "base", "model", "protocol"]) $(role + "-" + field).value = profile[field] ?? (field === "protocol" ? "chat" : "");
  $(role + "-key").value = "";
  const label = profile.key_unavailable ? "请重新填写此账户的密钥。" : profile.has_key ? "密钥已配置。" : profile.configured ? "本机地址无需密钥。" : "尚未配置密钥。";
  const preset = state.providers[profile.provider];
  $(role + "-key-state").textContent = label + " 请求地址 " + profile.base.split("?")[0] + preset.suffix;
  showDestination(role);
}
function requireAppliedProfiles(selected, ignoreKey = false) {
  for (const role of selected) {
    const form = profileInput(role);
    if ((role === "reviewer" && form.input_limit !== applied[role].input_limit) || Object.entries(form).some(([field, value]) => value !== applied[role][field])
        || (!ignoreKey && $(role + "-key").value)) {
      openSettings();
      throw Error("请先应用" + roles[role] + "模型设置。");
    }
  }
}
