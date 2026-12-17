import axios from 'axios'
import request from '@/utils/request'
import { getToken } from '@/utils/auth'

export function listClassesApi(params = {}) {
  return request({
    url: '/api/course-classes',
    method: 'get',
    params
  })
}

export function createClassApi(data) {
  return request({
    url: '/api/course-classes',
    method: 'post',
    data
  })
}

export function updateClassApi(id, data) {
  return request({
    url: `/api/course-classes/${id}`,
    method: 'put',
    data
  })
}

export function deleteClassApi(id) {
  return request({
    url: `/api/course-classes/${id}`,
    method: 'delete'
  })
}

export function getClassStudentsApi(id) {
  return request({
    url: `/api/course-classes/${id}/students`,
    method: 'get'
  })
}

/** 全量设置教学班学生名单 */
export function setClassStudentsApi(id, userIds) {
  return request({
    url: `/api/course-classes/${id}/students`,
    method: 'put',
    data: { user_ids: userIds }
  })
}

/** 上传 Excel 课表，返回成功/失败行数与错误行报告 */
export function importClassesApi(file) {
  const formData = new FormData()
  formData.append('file', file)
  return request({
    url: '/api/course-classes/import',
    method: 'post',
    data: formData,
    timeout: 120000
  })
}

/** 下载导入模板（二进制文件，直接用 axios 拿 blob，不走统一 JSON 拦截器） */
export function downloadClassTemplateApi() {
  const baseURL = import.meta.env.VITE_API_BASE_URL || ''
  const token = getToken()
  return axios.get(`${baseURL}/api/course-classes/template`, {
    responseType: 'blob',
    timeout: 60000,
    headers: token ? { Authorization: `Bearer ${token}` } : {}
  })
}
