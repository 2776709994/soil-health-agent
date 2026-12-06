<template>
  <section class="workspace-page library-page" aria-labelledby="library-title">
    <header class="workspace-page-heading">
      <div>
        <h1 id="library-title">资料库</h1>
        <p>第五组提交终稿。报告和数据单展示原始示例，当前情景以工作台核算结果为准。</p>
      </div>
    </header>

    <div class="library-grid">
      <ul class="workspace-list library-menu" aria-label="资料列表">
        <li v-for="doc in documents" :key="doc.id">
          <button type="button" class="workspace-list-button" :aria-pressed="selected === doc.id"
            @click="selected = doc.id">
            <span class="workspace-file-icon"><app-icon :name="doc.icon" :size="17" /></span>
            <span class="workspace-list-text">
              <strong>{{ doc.label }}</strong>
              <small>{{ doc.origin }}</small>
            </span>
          </button>
        </li>
      </ul>

      <article :key="selectedDoc.id" class="library-preview" :aria-label="selectedDoc.label">
        <MarkdownView :text="selectedDoc.text" />
      </article>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import MarkdownView from '@/components/MarkdownView.vue'
import report from '../../../agent-workspace/data/group-report.md?raw'
import data from '../../../agent-workspace/data/group-data.md?raw'
import references from '../../../agent-workspace/data/group-references.md?raw'

const documents = [
  { id: 'report', label: '第五组技术报告', origin: '5组技术报告(6).docx', icon: 'fileText', text: report },
  { id: 'data', label: '第五组数据单', origin: '5组agent_数据单_V1 (6).xlsx', icon: 'layers', text: data },
  { id: 'references', label: '参考文献目录', origin: '终稿原列书目', icon: 'book', text: references },
]
const selected = ref(documents[0].id)
const selectedDoc = computed(() => documents.find(doc => doc.id === selected.value))
</script>
