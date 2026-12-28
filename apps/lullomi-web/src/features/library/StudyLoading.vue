<script setup lang="ts">
import { LoaderCircle } from '@lucide/vue'
</script>

<template>
  <span aria-live="polite"><LoaderCircle aria-hidden="true" /><slot /></span>
</template>

<style scoped>
span {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
@media (prefers-reduced-motion: no-preference) {
  svg {
    animation: spin 0.9s linear infinite;
  }
}
@keyframes spin {
  to {
    transform: rotate(1turn);
  }
}
</style>
