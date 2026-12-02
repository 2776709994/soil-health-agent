<script setup>
const props = defineProps({ agent: Boolean })
const emit = defineEmits(['open-agent'])

function openAgent(event) {
  if (props.agent && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
    event.preventDefault()
    emit('open-agent')
  }
}
</script>

<template>
  <header class="workspace-header">
    <div class="workspace-brand">
      <img src="/soil-brand.png" width="38" height="38" alt="" />
      <div>
        <strong>盐碱地精准改良</strong>
        <p>土壤健康诊断与精准改良智能体</p>
      </div>
    </div>
    <nav class="workspace-switch" aria-label="工作台切换">
      <a href="./" :aria-current="agent ? undefined : 'page'">诊断工作台</a>
      <a href="./agent.html" :aria-current="agent ? 'page' : undefined" @click="openAgent">Agent 工作台</a>
    </nav>
  </header>
</template>
