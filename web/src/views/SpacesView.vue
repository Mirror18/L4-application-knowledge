<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api";
import { notify, refreshSpaces, store } from "../store";
import type { SearchHit } from "../types";

const name = ref("");
const spaceType = ref<"document" | "code_repo" | "web_snapshot">("document");
const description = ref("");
const isPublic = ref(true);

const activeSpaceId = ref("");
const docUri = ref("");
const docTitle = ref("");
const docContent = ref("");
const directory = ref("");

const searchQuery = ref("");
const searchHits = ref<SearchHit[]>([]);
const searchBusy = ref(false);
const busy = ref(false);

async function createSpace() {
  if (!name.value.trim()) {
    notify("请输入空间名称", "warning");
    return;
  }
  busy.value = true;
  try {
    await api.createSpace({
      name: name.value.trim(),
      space_type: spaceType.value,
      description: description.value.trim() || undefined,
      is_public: isPublic.value,
    });
    notify("空间已创建", "success");
    name.value = "";
    description.value = "";
    await refreshSpaces();
  } catch (error) {
    notify(`创建失败: ${error}`, "error");
  } finally {
    busy.value = false;
  }
}

async function uploadDocument() {
  if (!activeSpaceId.value || !docUri.value.trim() || !docContent.value.trim()) {
    notify("请选择空间并填写 URI 与正文", "warning");
    return;
  }
  busy.value = true;
  try {
    const result = await api.uploadDocument(activeSpaceId.value, {
      uri: docUri.value.trim(),
      title: docTitle.value.trim() || undefined,
      content: docContent.value,
      kind: "document",
    });
    notify(result.skipped ? "内容未变化，已跳过" : `已入库，生成 ${result.chunk_count} 个切片`, "success");
    docUri.value = "";
    docTitle.value = "";
    docContent.value = "";
    await refreshSpaces();
  } catch (error) {
    notify(`上传失败: ${error}`, "error");
  } finally {
    busy.value = false;
  }
}

async function mountDirectory() {
  if (!activeSpaceId.value || !directory.value.trim()) {
    notify("请选择空间并填写目录路径", "warning");
    return;
  }
  busy.value = true;
  try {
    const result = await api.mountDirectory(activeSpaceId.value, directory.value.trim());
    notify(`已挂载 ${result.count} 个文件`, "success");
    await refreshSpaces();
  } catch (error) {
    notify(`挂载失败: ${error}`, "error");
  } finally {
    busy.value = false;
  }
}

async function removeSpace(spaceId: string) {
  if (!confirm("确定删除该空间及其全部切片与证据？")) return;
  try {
    await api.deleteSpace(spaceId);
    notify("空间已删除", "success");
    await refreshSpaces();
  } catch (error) {
    notify(`删除失败: ${error}`, "error");
  }
}

async function runSearch() {
  if (!searchQuery.value.trim()) {
    notify("请输入检索词", "warning");
    return;
  }
  searchBusy.value = true;
  try {
    const { hits } = await api.searchSpaces(
      searchQuery.value.trim(),
      activeSpaceId.value ? [activeSpaceId.value] : [],
    );
    searchHits.value = hits;
  } catch (error) {
    notify(`检索失败: ${error}`, "error");
  } finally {
    searchBusy.value = false;
  }
}

onMounted(() => {
  void refreshSpaces();
});
</script>

<template>
  <div class="grid gap-4 lg:grid-cols-3">
    <section class="card">
      <h2 class="mb-3 text-lg font-semibold">创建知识空间</h2>
      <div class="mb-3">
        <p class="label">名称</p>
        <input v-model="name" class="input" placeholder="例如：客服知识库" />
      </div>
      <div class="mb-3">
        <p class="label">类型</p>
        <select v-model="spaceType" class="input">
          <option value="document">document · 文档知识库</option>
          <option value="code_repo">code_repo · 代码仓库</option>
          <option value="web_snapshot">web_snapshot · 网页快照</option>
        </select>
      </div>
      <div class="mb-3">
        <p class="label">描述（用于语义路由）</p>
        <input v-model="description" class="input" placeholder="包含退款、发票、售后等客服文档" />
      </div>
      <label class="mb-3 flex items-center gap-2 text-sm text-ink-muted">
        <input v-model="isPublic" type="checkbox" />
        公共空间（所有租户可见）
      </label>
      <button class="btn-primary w-full" :disabled="busy" @click="createSpace">创建空间</button>
    </section>

    <section class="card">
      <h2 class="mb-3 text-lg font-semibold">导入内容</h2>
      <div class="mb-3">
        <p class="label">目标空间</p>
        <select v-model="activeSpaceId" class="input">
          <option value="">请选择空间</option>
          <option v-for="space in store.spaces" :key="space.id" :value="space.id">
            {{ space.name }} ({{ space.space_type }})
          </option>
        </select>
      </div>
      <div class="mb-3">
        <p class="label">文档 URI</p>
        <input v-model="docUri" class="input" placeholder="docs/refund.md 或 https://..." />
      </div>
      <div class="mb-3">
        <p class="label">标题（可选）</p>
        <input v-model="docTitle" class="input" placeholder="退款政策" />
      </div>
      <div class="mb-3">
        <p class="label">正文</p>
        <textarea v-model="docContent" rows="4" class="input" placeholder="粘贴文档内容…" />
      </div>
      <button class="btn-primary w-full" :disabled="busy" @click="uploadDocument">
        上传文档并建索引
      </button>

      <div class="mt-4 border-t border-slate-100 pt-4">
        <p class="label">挂载本地代码目录</p>
        <div class="flex gap-2">
          <input v-model="directory" class="input" placeholder="/path/to/repo" />
          <button class="btn-secondary whitespace-nowrap" :disabled="busy" @click="mountDirectory">
            挂载
          </button>
        </div>
      </div>

      <div class="mt-4 border-t border-slate-100 pt-4">
        <p class="label">混合检索验证（Dense + BM25）</p>
        <div class="flex gap-2">
          <input
            v-model="searchQuery"
            class="input"
            placeholder="输入关键词验证命中切片"
            @keyup.enter="runSearch"
          />
          <button class="btn-secondary whitespace-nowrap" :disabled="searchBusy" @click="runSearch">
            {{ searchBusy ? "检索中…" : "检索" }}
          </button>
        </div>
        <ul v-if="searchHits.length" class="mt-2 space-y-1">
          <li v-for="hit in searchHits" :key="hit.chunk_id" class="panel text-xs">
            <div class="flex justify-between gap-2">
              <span class="truncate font-mono text-ink-strong">{{ hit.uri }}</span>
              <span class="badge bg-brand-100 text-brand-700">{{ hit.score.toFixed(3) }}</span>
            </div>
            <p class="mt-1 line-clamp-2 text-ink-muted">{{ hit.content }}</p>
          </li>
        </ul>
        <p v-else-if="searchBusy" class="mt-2 text-xs text-ink-faint">检索中…</p>
      </div>
    </section>

    <section class="card">
      <div class="mb-3 flex items-center justify-between">
        <h2 class="text-lg font-semibold">已有空间</h2>
        <button class="btn-secondary py-1 text-xs" @click="refreshSpaces">刷新</button>
      </div>
      <div v-if="store.spaces.length === 0" class="empty-state">暂无空间，请在左侧创建</div>
      <ul class="space-y-2">
        <li
          v-for="space in store.spaces"
          :key="space.id"
          class="rounded-lg border border-slate-200 px-3 py-2"
        >
          <div class="flex items-center justify-between gap-2">
            <div>
              <p class="text-sm font-medium text-ink-strong">{{ space.name }}</p>
              <p class="text-xs text-ink-faint">{{ space.id }} · {{ space.space_type }}</p>
            </div>
            <button class="text-xs text-rose-500 hover:underline" @click="removeSpace(space.id)">
              删除
            </button>
          </div>
          <p v-if="space.description" class="mt-1 text-xs text-ink-muted">{{ space.description }}</p>
          <div class="mt-1 flex flex-wrap gap-2 text-xs text-ink-muted">
            <span class="badge bg-slate-100">{{ space.is_public ? "公共" : "私有" }}</span>
            <span v-if="space.stats">
              资产 {{ space.stats.artifacts }} · 切片 {{ space.stats.chunks }} · 证据 {{ space.stats.evidences }}
            </span>
          </div>
        </li>
      </ul>
    </section>
  </div>
</template>
