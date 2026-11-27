<template>
  <section class="provider-settings workspace-page">
    <h1>模型设置</h1>
    <p class="settings-note">默认 Provider 用于 Agent 对话和首页重新分析。</p>
    <p v-if="status" role="status" class="settings-note">{{ status }}</p>
    <p v-if="error" role="alert" class="settings-error">{{ error }}</p>
    <button v-if="loadFailed" class="settings-button" type="button" :disabled="busy" @click="load">
      重试
    </button>

    <ul v-if="providers.length" class="provider-list">
      <li v-for="provider in providers" :key="provider.id">
        <div>
          <strong>{{ provider.name }}</strong>
          <span v-if="provider.id === activeId" class="default-badge">默认</span>
          <p class="settings-note">{{ provider.model }} · {{ provider.configured ? '已配置密钥' : '待配置密钥' }}</p>
        </div>
        <div class="settings-actions">
          <button type="button" class="settings-button" :disabled="busy" @click="edit(provider)">编辑</button>
          <button
            v-if="provider.id !== activeId"
            type="button"
            class="settings-button"
            :disabled="busy || !provider.configured"
            @click="select(provider.id)"
          >设为默认</button>
        </div>
      </li>
    </ul>

    <button v-if="!formOpen && providers.length" class="settings-button primary" type="button" :disabled="busy" @click="edit()">
      添加 Provider
    </button>
    <form v-if="formOpen" class="provider-form" @submit.prevent="save">
      <h2>{{ editingId ? '编辑 Provider' : '添加 Provider' }}</h2>
      <label>名称 <input v-model.trim="form.name" required maxlength="80" :disabled="busy" /></label>
      <label>OpenAI 兼容 API 地址
        <input v-model.trim="form.base_url" type="url" required maxlength="500"
          placeholder="https://example.com/v1" :disabled="busy" />
      </label>
      <label>模型 ID <input v-model.trim="form.model" required maxlength="160" :disabled="busy" /></label>
      <label>API Key
        <input v-model.trim="form.api_key" type="password" autocomplete="new-password"
          :placeholder="editingId ? '留空保留现有密钥' : ''" maxlength="4096" :required="!editingId" :disabled="busy" />
      </label>
      <label v-if="!editingId" class="settings-checkbox">
        <input v-model="form.make_default" type="checkbox" :disabled="busy" /> 设为默认
      </label>
      <div class="settings-actions">
        <button class="settings-button primary" type="submit" :disabled="busy">保存</button>
        <button class="settings-button" type="button" :disabled="busy" @click="closeForm">取消</button>
      </div>
    </form>

    <form class="provider-form search-settings" @submit.prevent="saveBaidu">
      <h2>百度搜索</h2>
      <p class="settings-note">{{ baiduConfigured ? '已保存搜索凭证' : '填写百度千帆 API Key 后即可调用搜索工具。' }}</p>
      <label>百度千帆 API Key
        <input v-model.trim="baiduKey" type="password" autocomplete="new-password" maxlength="4096"
          :disabled="baiduBusy" required />
      </label>
      <div class="settings-actions">
        <button class="settings-button primary" type="submit" :disabled="baiduBusy || !baiduKey">保存搜索密钥</button>
        <span v-if="baiduStatus" role="status" class="settings-note">{{ baiduStatus }}</span>
      </div>
      <p v-if="baiduError" role="alert" class="settings-error">{{ baiduError }}</p>
    </form>
  </section>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { request } from '@/api/analysis'

const providers = ref([])
const activeId = ref('')
const busy = ref(false)
const loadFailed = ref(false)
const error = ref('')
const status = ref('')
const formOpen = ref(false)
const baiduConfigured = ref(false)
const baiduBusy = ref(false)
const baiduKey = ref('')
const baiduStatus = ref('')
const baiduError = ref('')
const editingId = ref('')
const form = reactive({ name: '', base_url: '', model: '', api_key: '', make_default: false })

async function update(path, options, success = '') {
  busy.value = true
  error.value = ''
  status.value = success ? '' : '正在加载模型设置…'
  try {
    const result = await request(path, options)
    providers.value = result.providers
    activeId.value = result.active_id
    status.value = success
    return true
  } catch (err) {
    status.value = ''
    error.value = err.message
    return false
  } finally {
    busy.value = false
  }
}

function json(method, body) {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

async function load() {
  loadFailed.value = !(await update('/api/providers'))
}

function edit(provider) {
  editingId.value = provider?.id || ''
  Object.assign(form, {
    name: provider?.name || '',
    base_url: provider?.base_url || '',
    model: provider?.model || '',
    api_key: '',
    make_default: false,
  })
  status.value = ''
  error.value = ''
  formOpen.value = true
}

function closeForm() {
  form.api_key = ''
  formOpen.value = false
}

async function save() {
  const id = editingId.value
  const path = id ? `/api/providers/${encodeURIComponent(id)}` : '/api/providers'
  if (await update(path, json(id ? 'PUT' : 'POST', form), '已保存 Provider。')) closeForm()
}

async function select(id) {
  await update('/api/providers/active', json('POST', { id }), '已更换默认 Provider。')
}

async function loadBaidu() {
  try {
    baiduConfigured.value = (await request('/api/search/baidu')).configured
  } catch (err) {
    baiduError.value = err.message
  }
}

async function saveBaidu() {
  baiduBusy.value = true
  baiduError.value = ''
  baiduStatus.value = ''
  try {
    const result = await request('/api/search/baidu', json('PUT', { api_key: baiduKey.value }))
    baiduConfigured.value = result.configured
    baiduKey.value = ''
    baiduStatus.value = '已保存。'
  } catch (err) {
    baiduError.value = err.message
  } finally {
    baiduBusy.value = false
  }
}

onMounted(() => {
  load()
  loadBaidu()
})
</script>

<style scoped>
.provider-settings { max-width: 810px; width: 100%; }
.provider-settings h1 { margin: 0 0 8px; font-size: 24px; }
.provider-settings h2 { margin: 0; font-size: 18px; }
.settings-note { color: var(--wb-muted); margin: 5px 0; overflow-wrap: anywhere; }
.settings-error { color: #a43826; }
.provider-list { padding: 0; margin: 18px 0; list-style: none; display: grid; gap: 10px; }
.provider-list li, .provider-form { border: 1px solid var(--wb-line); border-radius: var(--wb-radius); padding: 16px; background: var(--wb-surface); }
.provider-list li { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.settings-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.default-badge { margin-left: 8px; color: var(--wb-accent); background: var(--wb-accent-soft); border-radius: 8px; padding: 2px 7px; font-size: 12px; }
.provider-form { margin-top: 16px; display: grid; gap: 12px; }
.provider-form label { display: grid; gap: 4px; font-weight: 600; }
.provider-form label.settings-checkbox { display: flex; align-items: center; }
.provider-form input:not([type="checkbox"]), .settings-button { padding: 8px 10px; border-radius: var(--wb-control); border: 1px solid var(--wb-line); font: inherit; }
.settings-button { color: #214333; background: var(--wb-surface); cursor: pointer; }
.settings-button.primary { background: var(--wb-accent); color: white; border-color: var(--wb-accent); }
.settings-button:disabled { opacity: .6; cursor: default; }
</style>
