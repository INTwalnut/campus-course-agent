<template>
  <div>
    <el-card>
      <template #header>
        <div style="font-size: 16px; font-weight: bold">教学班管理</div>
      </template>
      <div class="toolbar">
        <el-select
          v-model="params.courseId"
          placeholder="按课程筛选"
          clearable
          filterable
          style="width: 200px"
          @change="load"
          @clear="load"
        >
          <el-option
            v-for="c in courseOptions"
            :key="c.id"
            :label="`${c.name}（${c.code}）`"
            :value="c.id"
          />
        </el-select>
        <el-select
          v-model="params.weekday"
          placeholder="按星期筛选"
          clearable
          style="width: 130px"
          @change="load"
          @clear="load"
        >
          <el-option
            v-for="item in weekdayOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <el-input
          v-model="params.teacher"
          placeholder="按教师筛选"
          clearable
          style="width: 160px"
          @keyup.enter="load"
          @clear="load"
        />
        <el-button type="primary" :icon="Search" @click="load">查询</el-button>
        <el-button type="success" :icon="Plus" @click="handleCreate">新增教学班</el-button>
        <el-button :icon="Download" @click="handleDownloadTemplate">下载模板</el-button>
        <el-button :icon="Upload" @click="openImport">导入课表</el-button>
      </div>
      <el-table
        v-loading="loading"
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
        :data="tableData"
        style="width: 100%"
      >
        <el-table-column label="课程" min-width="150">
          <template #default="{ row }">
            {{ row.course_name }}
            <span class="sub-text">（{{ row.course_code }}）</span>
          </template>
        </el-table-column>
        <el-table-column prop="teacher" label="任课教师" width="110" />
        <el-table-column prop="weekday_label" label="星期" width="80" />
        <el-table-column prop="period" label="节次" width="110" />
        <el-table-column prop="week_range" label="周次" width="110" />
        <el-table-column prop="location" label="地点" min-width="130" />
        <el-table-column prop="student_count" label="选课人数" width="100" />
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" text bg @click="handleEdit(row)">编辑</el-button>
            <el-button type="primary" text bg @click="openStudents(row)">学生</el-button>
            <el-button type="danger" text bg @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-tip">共 {{ tableData.length }} 个教学班，课程按周次规则自动展开到具体日期</div>
    </el-card>

    <!-- 新增/编辑教学班 -->
    <el-dialog
      v-model="dialogVisible"
      :title="form.id ? '编辑教学班' : '新增教学班'"
      width="520"
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="90px"
        style="padding-right: 20px; padding-top: 8px"
      >
        <el-form-item label="课程" prop="course_id">
          <el-select v-model="form.course_id" placeholder="选择课程" filterable style="width: 100%">
            <el-option
              v-for="c in courseOptions"
              :key="c.id"
              :label="`${c.name}（${c.code}）`"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="任课教师" prop="teacher">
          <el-input v-model="form.teacher" maxlength="50" placeholder="例如：张老师" />
        </el-form-item>
        <el-form-item label="星期" prop="weekday">
          <el-select v-model="form.weekday" style="width: 100%">
            <el-option
              v-for="item in weekdayOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="节次" prop="start_period">
          <div class="range-row">
            <span>第</span>
            <el-input-number v-model="form.start_period" :min="1" :max="12" controls-position="right" />
            <span>节 至 第</span>
            <el-input-number v-model="form.end_period" :min="1" :max="12" controls-position="right" />
            <span>节</span>
          </div>
        </el-form-item>
        <el-form-item label="周次" prop="start_week">
          <div class="range-row">
            <span>第</span>
            <el-input-number v-model="form.start_week" :min="1" :max="30" controls-position="right" />
            <span>周 至 第</span>
            <el-input-number v-model="form.end_week" :min="1" :max="30" controls-position="right" />
            <span>周</span>
          </div>
        </el-form-item>
        <el-form-item label="上课地点" prop="location">
          <el-input v-model="form.location" maxlength="100" placeholder="例如：教学楼 A201" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="formLoading" @click="handleSave">确定</el-button>
      </template>
    </el-dialog>

    <!-- 选课学生 -->
    <el-dialog v-model="studentDialogVisible" title="教学班学生" width="520" destroy-on-close>
      <div class="dialog-tip">{{ studentForm.classLabel }}</div>
      <el-select
        v-model="studentForm.userIds"
        multiple
        filterable
        collapse-tags
        collapse-tags-tooltip
        placeholder="选择学生（可多选）"
        style="width: 100%"
      >
        <el-option
          v-for="u in studentOptions"
          :key="u.id"
          :label="`${u.name}（${u.username}）`"
          :value="u.id"
        />
      </el-select>
      <template #footer>
        <el-button @click="studentDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="studentSaving" @click="saveStudents">保存</el-button>
      </template>
    </el-dialog>

    <!-- Excel 导入 -->
    <el-dialog v-model="importDialogVisible" title="导入 Excel 课表" width="620" destroy-on-close>
      <div class="dialog-tip">
        按模板逐行填写「用户名、课程代码/名称、任课教师、星期、起止节次、起止周、地点」。
        每行表示一位学生选上一个教学班，校验失败的行不会入库，并在下方列出原因。
      </div>
      <div class="import-actions">
        <el-button :icon="Download" @click="handleDownloadTemplate">下载模板</el-button>
        <el-upload
          ref="uploadRef"
          :auto-upload="false"
          :limit="1"
          accept=".xlsx"
          :on-change="handleFileChange"
          :on-remove="handleFileRemove"
        >
          <el-button type="primary" plain :icon="Upload">选择 Excel 文件</el-button>
        </el-upload>
        <el-button type="primary" :loading="importing" @click="handleImport">开始导入</el-button>
      </div>
      <template v-if="importResult">
        <el-alert
          :type="importResult.failed_rows > 0 ? 'warning' : 'success'"
          :closable="false"
          show-icon
          style="margin-top: 12px"
          :title="`共 ${importResult.total_rows} 行：成功 ${importResult.success_rows} 行，失败 ${importResult.failed_rows} 行`"
          :description="`新建教学班 ${importResult.created_classes} 个，新增选课 ${importResult.created_enrollments} 条`"
        />
        <el-table
          v-if="importResult.errors && importResult.errors.length"
          :data="importResult.errors"
          size="small"
          style="margin-top: 10px"
          max-height="260"
        >
          <el-table-column prop="row" label="Excel 行号" width="110" />
          <el-table-column prop="message" label="失败原因" />
        </el-table>
      </template>
      <template #footer>
        <el-button @click="importDialogVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>
<script setup>
defineOptions({ name: 'ScheduleManage' })
import { Download, Plus, Search, Upload } from '@element-plus/icons-vue'
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createClassApi,
  deleteClassApi,
  downloadClassTemplateApi,
  getClassStudentsApi,
  importClassesApi,
  listClassesApi,
  setClassStudentsApi,
  updateClassApi
} from '@/api/courseClass'
import { listCoursesApi } from '@/api/course'
import { getUserPageList } from '@/api/user'

const weekdayOptions = [
  { value: 1, label: '周一' },
  { value: 2, label: '周二' },
  { value: 3, label: '周三' },
  { value: 4, label: '周四' },
  { value: 5, label: '周五' },
  { value: 6, label: '周六' },
  { value: 7, label: '周日' }
]

const params = reactive({
  courseId: null,
  weekday: null,
  teacher: ''
})
const loading = ref(false)
const tableData = ref([])
const studentOptions = ref([])
const courseOptions = ref([])

const dialogVisible = ref(false)
const formRef = ref()
const formLoading = ref(false)
const form = reactive({
  id: null,
  course_id: null,
  teacher: '',
  weekday: 1,
  start_period: 1,
  end_period: 2,
  start_week: 1,
  end_week: 16,
  location: ''
})

const validatePeriodRange = (rule, value, callback) => {
  if (value < form.start_period) {
    callback(new Error('结束节次不能早于开始节次'))
  } else {
    callback()
  }
}
const validateWeekRange = (rule, value, callback) => {
  if (value < form.start_week) {
    callback(new Error('结束周不能早于起始周'))
  } else {
    callback()
  }
}

const rules = {
  course_id: [{ required: true, message: '请选择课程', trigger: 'change' }],
  teacher: [{ required: true, message: '请输入任课教师', trigger: 'blur' }],
  weekday: [{ required: true, message: '请选择星期', trigger: 'change' }],
  start_period: [{ required: true, message: '请选择开始节次', trigger: 'change' }],
  end_period: [{ validator: validatePeriodRange, trigger: 'change' }],
  start_week: [{ required: true, message: '请选择起始周', trigger: 'change' }],
  end_week: [{ validator: validateWeekRange, trigger: 'change' }]
}

const resetForm = () => {
  Object.assign(form, {
    id: null,
    course_id: null,
    teacher: '',
    weekday: 1,
    start_period: 1,
    end_period: 2,
    start_week: 1,
    end_week: 16,
    location: ''
  })
}

const loadStudents = async () => {
  const res = await getUserPageList({ page: 1, page_size: 200 })
  if (res.code === 200) {
    studentOptions.value = (res.data?.list || []).filter((u) => u.role === 'student')
  }
}

const loadCourses = async () => {
  const res = await listCoursesApi()
  if (res.code === 200) {
    courseOptions.value = (res.data || []).filter((c) => c.status === 1)
  }
}

const load = async () => {
  loading.value = true
  try {
    const res = await listClassesApi({
      course_id: params.courseId ?? undefined,
      weekday: params.weekday ?? undefined,
      teacher: params.teacher || undefined
    })
    if (res.code === 200) {
      tableData.value = res.data || []
    }
  } finally {
    loading.value = false
  }
}

const handleCreate = () => {
  resetForm()
  dialogVisible.value = true
}

const handleEdit = (row) => {
  resetForm()
  Object.assign(form, {
    id: row.id,
    course_id: row.course_id,
    teacher: row.teacher,
    weekday: row.weekday,
    start_period: row.start_period,
    end_period: row.end_period,
    start_week: row.start_week,
    end_week: row.end_week,
    location: row.location || ''
  })
  dialogVisible.value = true
}

const handleSave = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  if (form.end_period < form.start_period) {
    ElMessage.warning('结束节次不能早于开始节次')
    return
  }
  if (form.end_week < form.start_week) {
    ElMessage.warning('结束周不能早于起始周')
    return
  }
  formLoading.value = true
  try {
    const payload = {
      course_id: form.course_id,
      teacher: form.teacher,
      weekday: form.weekday,
      start_period: form.start_period,
      end_period: form.end_period,
      start_week: form.start_week,
      end_week: form.end_week,
      location: form.location || ''
    }
    const res = form.id
      ? await updateClassApi(form.id, payload)
      : await createClassApi(payload)
    if (res.code === 200) {
      dialogVisible.value = false
      ElMessage.success('操作成功')
      load()
    }
  } finally {
    formLoading.value = false
  }
}

const handleDelete = (row) => {
  ElMessageBox.confirm(
    `确认删除教学班「${row.course_name} · ${row.teacher} · ${row.weekday_label} ${row.period} ${row.week_range}」？选课关系会一并删除。`,
    '确认删除',
    { type: 'warning' }
  ).then(async () => {
    const res = await deleteClassApi(row.id)
    if (res.code === 200) {
      ElMessage.success('已删除')
      load()
    }
  }).catch(() => {})
}

// ---------------------------------------------------------------- 选课学生
const studentDialogVisible = ref(false)
const studentSaving = ref(false)
const studentForm = reactive({ classId: null, classLabel: '', userIds: [] })

const openStudents = async (row) => {
  studentForm.classId = row.id
  studentForm.classLabel = `${row.course_name} · ${row.teacher} · ${row.weekday_label} ${row.period} ${row.week_range}`
  studentForm.userIds = []
  studentDialogVisible.value = true
  const res = await getClassStudentsApi(row.id)
  if (res.code === 200) {
    studentForm.userIds = (res.data || []).map((u) => u.id)
  }
}

const saveStudents = async () => {
  studentSaving.value = true
  try {
    const res = await setClassStudentsApi(studentForm.classId, studentForm.userIds)
    if (res.code === 200) {
      studentDialogVisible.value = false
      ElMessage.success('已保存选课名单')
      load()
    }
  } finally {
    studentSaving.value = false
  }
}

// ---------------------------------------------------------------- Excel 导入
const importDialogVisible = ref(false)
const importFile = ref(null)
const importing = ref(false)
const importResult = ref(null)
const uploadRef = ref()

const openImport = () => {
  importFile.value = null
  importResult.value = null
  importDialogVisible.value = true
}

const handleFileChange = (uploadFile) => {
  importFile.value = uploadFile.raw || null
  importResult.value = null
}

const handleFileRemove = () => {
  importFile.value = null
}

const handleDownloadTemplate = async () => {
  try {
    const res = await downloadClassTemplateApi()
    const blob = new Blob([res.data], {
      type:
        res.headers?.['content-type'] ||
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'course_class_import_template.xlsx'
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('模板下载失败，请稍后重试')
  }
}

const handleImport = async () => {
  if (!importFile.value) {
    ElMessage.warning('请先选择要导入的 Excel 文件')
    return
  }
  importing.value = true
  try {
    const res = await importClassesApi(importFile.value)
    if (res.code === 200) {
      importResult.value = res.data
      if (res.data.failed_rows > 0) {
        ElMessage.warning(`导入完成：成功 ${res.data.success_rows} 行，失败 ${res.data.failed_rows} 行`)
      } else {
        ElMessage.success(`导入成功：共 ${res.data.success_rows} 行`)
      }
      load()
    }
  } finally {
    importing.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadStudents(), loadCourses()])
  load()
})
</script>
<style scoped>
.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
}
.sub-text {
  color: #909399;
  font-size: 12px;
}
.table-tip {
  margin-top: 10px;
  color: #909399;
  font-size: 12px;
}
.range-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.dialog-tip {
  margin-bottom: 12px;
  color: #606266;
  font-size: 13px;
  line-height: 1.6;
}
.import-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
</style>
