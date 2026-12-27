<script setup lang="ts">
import { onMounted } from "vue";
import AppHeader from "./components/AppHeader.vue";
import CostMetrics from "./components/CostMetrics.vue";
import EvidenceDrawer from "./components/EvidenceDrawer.vue";
import Toast from "./components/Toast.vue";
import CodingView from "./views/CodingView.vue";
import RagView from "./views/RagView.vue";
import ResearchView from "./views/ResearchView.vue";
import SpacesView from "./views/SpacesView.vue";
import { initTabFromUrl, loadSystemInfo, store } from "./store";

onMounted(() => {
  initTabFromUrl();
  void loadSystemInfo();
});
</script>

<template>
  <div class="min-h-screen bg-surface-canvas pb-16">
    <AppHeader />

    <main class="mx-auto max-w-7xl px-4 py-5">
      <div class="mb-4">
        <CostMetrics />
      </div>

      <ResearchView v-if="store.ui.activeTab === 'research'" />
      <CodingView v-else-if="store.ui.activeTab === 'coding'" />
      <RagView v-else-if="store.ui.activeTab === 'rag'" />
      <SpacesView v-else />
    </main>

    <EvidenceDrawer />
    <Toast />
  </div>
</template>
