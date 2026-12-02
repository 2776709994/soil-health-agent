<template>
  <label class="soil-field">
    <span>{{ label }}</span>
    <span class="soil-field-control">
      <input type="number" inputmode="decimal" step="any" :id="id" :value="modelValue ?? ''" :disabled="disabled"
        :aria-invalid="issue?.level === 'bad' ? 'true' : undefined" :aria-describedby="issue ? id + '-issue' : undefined"
        @input="$emit('update:modelValue', Number.isFinite($event.target.valueAsNumber) ? $event.target.valueAsNumber : null)">
      <span v-if="unit">{{ unit }}</span>
    </span>
    <small v-if="issue" :id="id + '-issue'" :class="{ 'field-error': issue.level === 'bad' }">{{ issue.text }}</small>
  </label>
</template>

<script setup>
defineProps({
  id: { type: String, required: true },
  label: { type: String, required: true },
  unit: String,
  modelValue: Number,
  issue: Object,
  disabled: Boolean,
})
defineEmits(['update:modelValue'])
</script>
