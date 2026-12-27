<script setup lang="ts">
import { computed } from "vue";
import { store } from "../store";
import type { ToastMessage } from "../types";

const toast = computed(() => store.toast);

const toneStyle: Record<ToastMessage["tone"], string> = {
  info: "bg-slate-900 text-white",
  success: "bg-emerald-700 text-white",
  warning: "bg-amber-600 text-white",
  error: "bg-rose-700 text-white",
};
</script>

<template>
  <div
    v-if="toast"
    role="status"
    class="fixed bottom-5 left-1/2 z-50 -translate-x-1/2 rounded-lg px-4 py-2 text-sm shadow-lg"
    :class="toneStyle[toast.tone]"
  >
    {{ toast.message }}
  </div>
</template>
