<template>
  <div>
    <el-card>
      <template #header>
        <div style="font-size: 16px; font-weight: bold">学习计划</div>
      </template>

      <div class="weekly-stats" v-loading="statsLoading">
        <div class="stats-head">
          <span class="stats-title">本周完成率</span>
          <span class="stats-range">{{ stats.week_start }} ~ {{ stats.week_end }}</span>
        </div>
        <div class="stats-body">
          <el-progress
            :percentage="Number(stats.completion_rate) || 0"
            :stroke-width="14"
            :text-inside="true"
            class="stats-progress"
          />
          <div class="stats-detail">
            <template v-if="stats.total > 0">
              已完成 {{ stats.done }} / {{ stats.total }} 项任务（{{ stats.done_minutes }} /
              {{ stats.total_minutes }} 分钟）
            </template>
            <template v-else>本周还没有学习任务</template>
          </div>
        </div>
      </div>

      <el-form @submit.prevent>
        <el-input
          v-model="content"
          type="textarea"
          :rows="3"
          maxlength="2000"
          show-word-limit
          placeholder="填写一段学习计划并保存（预习 / 复习均可）"
        />
        <div style="margin-top: 10px">
          <el-button type="primary" :loading="saving" @click="handleSave">保存</el-button>
        </div>
      </el-form>
      <el-divider />
      <el-table
        :data="tableData"
        v-loading="loading"
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
      >
        <el-table-column label="创建时间" width="180">
          <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
        </el-table-column>
        <el-table-column label="计划内容" min-width="260">
          <template #default="{ row }">
            <div class="plan-preview">{{ previewText(row.content) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="任务进度" width="110">
          <template #default="{ row }">
            <el-tag v-if="row.tasks && row.tasks.length" size="small" :type="taskTagType(row)">
              {{ taskDoneCount(row) }} / {{ row.tasks.length }}
            </el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link @click="openDetail(row)">查看</el-button>
            <el-button type="danger" link @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div style="margin-top: 10px; display: flex; justify-content: flex-end">
        <el-pagination
          v-model:current-page="params.page"
          v-model:page-size="params.pageSize"
          :total="total"
          background
          layout="total, prev, pager, next"
          @current-change="load"
        />
      </div>
    </el-card>
    <el-dialog v-model="detailVisible" title="计划详情" width="55%" destroy-on-close append-to-body>
      <div class="detail-meta">创建时间：{{ formatTime(detailRow?.create_time) }}</div>
      <div v-if="detailRow?.tasks?.length" class="task-section">
        <div class="task-section-title">
          任务清单（已完成 {{ detailTasksDone }} / {{ detailRow.tasks.length }}）
        </div>
        <div
          v-for="task in detailRow.tasks"
          :key="task.id"
          class="task-item"
          :class="{ 'task-done': task.done }"
        >
          <el-checkbox
            :model-value="task.done"
            :disabled="taskLoadingId === task.id"
            @change="(val) => toggleTask(task, val)"
          />
          <span class="task-date">{{ task.task_date }}</span>
          <el-tag v-if="task.course_name" size="small" type="info">{{ task.course_name }}</el-tag>
          <span class="task-title">{{ task.title }}</span>
          <span class="task-duration">{{ task.duration_min }} 分钟</span>
        </div>
      </div>
      <div class="plan-md" v-html="parseMarkdown(detailRow?.content)"></div>
    </el-dialog>
  </div>
</template>
<script setup>
defineOptions({ name: 'StudyPlan' })
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import {
  createStudyPlan,
  deleteStudyPlan,
  getWeeklyStats,
  listStudyPlans,
  updateStudyPlanTask
} from '@/api/studyPlan'

marked.setOptions({
  gfm: true,
  breaks: true
})

const content = ref('')
const saving = ref(false)
const loading = ref(false)
const statsLoading = ref(false)
const taskLoadingId = ref(null)
const params = reactive({
  page: 1,
  pageSize: 10
})
const tableData = ref([])
const total = ref(0)
const detailVisible = ref(false)
const detailRow = ref(null)
const stats = ref({
  week_start: '',
  week_end: '',
  total: 0,
  done: 0,
  completion_rate: 0,
  total_minutes: 0,
  done_minutes: 0
})

const parseMarkdown = (text) => {
  if (!text) return ''
  const rawHtml = marked.parse(String(text).replace(/\r\n/g, '\n'))
  return DOMPurify.sanitize(rawHtml, { USE_PROFILES: { html: true } })
}

const previewText = (text, maxLen = 120) => {
  if (!text) return '-'
  const plain = String(text)
    .replace(/\r\n/g, '\n')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/\|/g, ' ')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/[*_~`>#\-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  if (!plain) return '-'
  return plain.length > maxLen ? `${plain.slice(0, maxLen)}…` : plain
}

const formatTime = (value) => {
  if (!value) return '-'
  const text = String(value).replace('T', ' ')
  return text.length >= 19 ? text.slice(0, 19) : text
}

const taskDoneCount = (row) => (row.tasks || []).filter((task) => task.done).length
const taskTagType = (row) => {
  const done = taskDoneCount(row)
  const totalTasks = row.tasks.length
  if (done === 0) return 'info'
  return done === totalTasks ? 'success' : 'warning'
}
const detailTasksDone = computed(
  () => (detailRow.value?.tasks || []).filter((task) => task.done).length
)

const loadStats = async () => {
  statsLoading.value = true
  try {
    const res = await getWeeklyStats()
    if (res.code === 200 && res.data) {
      stats.value = res.data
    }
  } finally {
    statsLoading.value = false
  }
}

const load = async () => {
  loading.value = true
  try {
    const res = await listStudyPlans({
      page: params.page,
      page_size: params.pageSize
    })
    if (res.code === 200) {
      tableData.value = res.data?.list || []
      total.value = res.data?.total || 0
    }
  } finally {
    loading.value = false
  }
}

const openDetail = (row) => {
  detailRow.value = row
  detailVisible.value = true
}

const toggleTask = async (task, done) => {
  taskLoadingId.value = task.id
  try {
    const res = await updateStudyPlanTask(task.id, done)
    if (res.code === 200) {
      task.done = res.data.done
      await loadStats()
    }
  } finally {
    taskLoadingId.value = null
  }
}

const handleSave = async () => {
  if (!content.value.trim()) {
    ElMessage.warning('请填写计划内容')
    return
  }
  saving.value = true
  try {
    const res = await createStudyPlan(content.value.trim())
    if (res.code === 200) {
      ElMessage.success('已保存')
      content.value = ''
      params.page = 1
      await load()
      await loadStats()
    }
  } finally {
    saving.value = false
  }
}

const handleDelete = (row) => {
  ElMessageBox.confirm('确认删除这条学习计划？', '确认删除', { type: 'warning' }).then(async () => {
    const res = await deleteStudyPlan(row.id)
    if (res.code === 200) {
      ElMessage.success('已删除')
      await load()
      await loadStats()
    }
  }).catch(() => {})
}

onMounted(() => {
  load()
  loadStats()
})
</script>
<style scoped>
.weekly-stats {
  margin-bottom: 16px;
  padding: 12px 14px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  background-color: #fafcff;
}
.stats-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.stats-title {
  font-size: 14px;
  font-weight: bold;
  color: #303133;
}
.stats-range {
  font-size: 12px;
  color: #909399;
}
.stats-body {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}
.stats-progress {
  flex: 1;
  min-width: 200px;
}
.stats-detail {
  font-size: 13px;
  color: #606266;
}
.plan-preview {
  line-height: 1.5;
  color: #606266;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}
.muted {
  color: #c0c4cc;
}
.detail-meta {
  margin-bottom: 12px;
  color: #909399;
  font-size: 13px;
}
.task-section {
  margin-bottom: 14px;
  padding: 10px 12px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  background-color: #fafafa;
}
.task-section-title {
  font-size: 13px;
  font-weight: bold;
  color: #303133;
  margin-bottom: 8px;
}
.task-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
  font-size: 13px;
  color: #303133;
}
.task-item.task-done .task-title {
  color: #909399;
  text-decoration: line-through;
}
.task-date {
  color: #606266;
  font-variant-numeric: tabular-nums;
}
.task-title {
  flex: 1;
  word-break: break-word;
}
.task-duration {
  color: #909399;
  font-size: 12px;
  white-space: nowrap;
}
.plan-md {
  line-height: 1.6;
  overflow-x: auto;
  max-height: 50vh;
  overflow-y: auto;
  padding: 4px 0;
}
.plan-md :deep(p) {
  margin: 0.35em 0;
}
.plan-md :deep(ul),
.plan-md :deep(ol) {
  margin: 0.35em 0;
  padding-left: 1.3em;
}
</style>
