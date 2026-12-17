<template>
  <div>
    <el-card>
      <template #header>
        <div style="font-size: 16px; font-weight: bold">我的课表</div>
      </template>
      <div class="toolbar">
        <el-date-picker
          v-model="params.date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="按日期查看某一天，清空则显示本周"
          clearable
          @change="handleSearch"
          @clear="handleSearch"
        />
        <el-button type="primary" @click="handleSearch">查询</el-button>
        <el-button @click="resetWeek">回到本周</el-button>
        <span class="toolbar-hint">课程由教学班按周次规则自动展开到具体日期</span>
      </div>
      <el-table
        :data="tableData"
        v-loading="loading"
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
      >
        <el-table-column prop="date" label="日期" width="120" />
        <el-table-column prop="weekday_label" label="星期" width="80" />
        <el-table-column label="节次" width="110">
          <template #default="{ row }">{{ row.period }}</template>
        </el-table-column>
        <el-table-column prop="course_name" label="课程" min-width="140" />
        <el-table-column prop="teacher" label="教师" width="100" />
        <el-table-column prop="location" label="地点" min-width="120" />
        <el-table-column label="教学周" width="90">
          <template #default="{ row }">第{{ row.week_no }}周</template>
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
  </div>
</template>
<script setup>
defineOptions({ name: 'Schedule' })
import { onMounted, reactive, ref } from 'vue'
import { listSchedulesApi } from '@/api/schedule'

const params = reactive({
  page: 1,
  pageSize: 10,
  date: null
})
const loading = ref(false)
const tableData = ref([])
const total = ref(0)

const load = async () => {
  loading.value = true
  try {
    const res = await listSchedulesApi({
      page: params.page,
      page_size: params.pageSize,
      date: params.date || undefined
    })
    if (res.code === 200) {
      tableData.value = res.data?.list || []
      total.value = res.data?.total || 0
    }
  } finally {
    loading.value = false
  }
}

const handleSearch = () => {
  params.page = 1
  load()
}

const resetWeek = () => {
  params.date = null
  params.page = 1
  load()
}

onMounted(() => {
  load()
})
</script>
<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.toolbar-hint {
  color: #909399;
  font-size: 12px;
}
</style>
