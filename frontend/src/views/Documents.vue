<template>
  <div>
    <el-card>
      <template #header>
        <div class="card-header">
          <div class="card-title">文档管理</div>
          <div class="card-tip">支持 TXT / Markdown / PDF / DOCX，单文件不超过 100MB</div>
        </div>
      </template>

      <el-upload
        v-model:file-list="fileList"
        :auto-upload="false"
        multiple
        accept=".txt,.md,.pdf,.docx"
        drag
      >
        <div class="upload-tip">把课程资料拖到这里，或<em>点击选择文件</em></div>
      </el-upload>

      <div class="upload-actions">
        <el-select
          v-model="courseId"
          clearable
          placeholder="关联课程（可选，不选为通用资料）"
          class="course-select"
        >
          <el-option
            v-for="course in courses"
            :key="course.id"
            :label="course.name"
            :value="course.id"
          />
        </el-select>
        <el-button :disabled="uploading" @click="fileList = []">清空</el-button>
        <el-button type="primary" :loading="uploading" @click="handleUpload">上传资料</el-button>
      </div>

      <el-divider />

      <el-table
        :data="pageRows"
        v-loading="loading"
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
      >
        <el-table-column prop="original_name" label="文件名" min-width="240" show-overflow-tooltip />
        <el-table-column label="大小" width="110">
          <template #default="{ row }">{{ formatSize(row.size) }}</template>
        </el-table-column>
        <el-table-column prop="ext" label="类型" width="90" />
        <el-table-column label="关联课程" width="140" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.course_name">{{ row.course_name }}</span>
            <el-tag v-else type="info" size="small">通用资料</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="入库状态" width="110">
          <template #default="{ row }">
            <el-tag :type="row.ingested ? 'success' : 'warning'" size="small">
              {{ row.ingested ? '已入库' : '未入库' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="上传时间" width="180">
          <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link @click="openPreview(row)">预览</el-button>
            <el-button type="warning" link :disabled="busy" @click="handleReingest(row)">
              重新入库
            </el-button>
            <el-button type="danger" link @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="tableData.length"
          :page-sizes="[10, 20, 50]"
          background
          layout="total, sizes, prev, pager, next"
        />
      </div>
    </el-card>

    <el-dialog v-model="previewVisible" title="文档预览" width="60%" destroy-on-close>
      <div class="preview-meta">
        {{ previewTitle }} · 共 {{ previewChars }} 字
      </div>
      <!-- 正文用文本插值显示，保留换行，不渲染成 HTML -->
      <div class="preview-body">{{ previewText }}</div>
    </el-dialog>
  </div>
</template>

<script setup>
defineOptions({ name: 'Documents' })

import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  deleteDocumentApi,
  listDocumentsApi,
  previewDocumentApi,
  reingestDocumentApi,
  uploadDocumentsApi
} from '@/api/document'
import { listCoursesApi } from '@/api/course'

const tableData = ref([])
const fileList = ref([])
const courses = ref([])
const courseId = ref(null)
const loading = ref(false)
const uploading = ref(false)
const busy = ref(false)

const page = ref(1)
const pageSize = ref(10)

const previewVisible = ref(false)
const previewTitle = ref('')
const previewText = ref('')
const previewChars = ref(0)
// 连续点不同文件的“预览”时，只让最后一次请求的结果落到弹窗
let previewRequestId = 0

const pageRows = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return tableData.value.slice(start, start + pageSize.value)
})

function formatSize(size) {
  if (!size && size !== 0) return '-'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 19)
}

function clampPage() {
  // 删掉最后一页最后一条后，页码要回退到仍有数据的页
  const maxPage = Math.max(1, Math.ceil(tableData.value.length / pageSize.value))
  if (page.value > maxPage) page.value = maxPage
}

async function loadCourses() {
  try {
    const res = await listCoursesApi()
    courses.value = res.data || []
  } catch {
    // 课程列表加载失败不影响文档列表，仅无法绑定课程
  }
}

async function load() {
  loading.value = true
  try {
    const res = await listDocumentsApi()
    tableData.value = res.data || []
    clampPage()
  } finally {
    loading.value = false
  }
}

async function handleUpload() {
  const files = fileList.value.map((item) => item.raw).filter(Boolean)
  if (!files.length) {
    ElMessage.warning('请先选择要上传的文件')
    return
  }
  uploading.value = true
  try {
    const res = await uploadDocumentsApi(files, courseId.value)
    ElMessage.success(res.message || '上传成功')
    fileList.value = []
    await load()
  } catch {
    // 具体错误提示由 request 拦截器统一弹出
  } finally {
    uploading.value = false
  }
}

async function openPreview(row) {
  previewRequestId += 1
  const requestId = previewRequestId
  previewTitle.value = row.original_name
  previewText.value = '加载中…'
  previewChars.value = 0
  previewVisible.value = true
  try {
    const res = await previewDocumentApi(row.id)
    if (requestId !== previewRequestId) return
    previewText.value = res.data?.text || ''
    previewChars.value = res.data?.char_count || 0
  } catch {
    if (requestId !== previewRequestId) return
    previewText.value = '预览失败，请查看后端日志'
  }
}

async function handleReingest(row) {
  busy.value = true
  try {
    await reingestDocumentApi(row.id)
    ElMessage.success('已重新入库')
    await load()
  } catch {
    // 拦截器已提示
  } finally {
    busy.value = false
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `删除「${row.original_name}」后，它的检索片段也会一并清除，确定继续？`,
      '删除确认',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await deleteDocumentApi(row.id)
    ElMessage.success('已删除')
    await load()
  } catch {
    // 拦截器已提示
  }
}

onMounted(() => {
  load()
  loadCourses()
})
</script>

<style scoped>
.card-header {
  display: flex;
  align-items: baseline;
  gap: 12px;
}
.card-title {
  font-size: 16px;
  font-weight: bold;
}
.card-tip {
  font-size: 12px;
  color: #909399;
}
.upload-tip {
  color: #606266;
  padding: 16px 0;
}
.upload-tip em {
  color: #409eff;
  font-style: normal;
}
.upload-actions {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
}
.course-select {
  width: 240px;
}
.pagination {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
}
.preview-meta {
  margin-bottom: 8px;
  font-size: 12px;
  color: #909399;
}
.preview-body {
  max-height: 60vh;
  overflow-y: auto;
  padding: 12px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  background-color: #fafbfc;
  white-space: pre-wrap;
  line-height: 1.8;
}
</style>
