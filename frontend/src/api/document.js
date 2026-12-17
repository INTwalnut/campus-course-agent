import request from '@/utils/request'

export function listDocumentsApi() {
  return request({
    url: '/api/documents',
    method: 'get'
  })
}

export function uploadDocumentsApi(files, courseId) {
  const formData = new FormData()
  // 后端用同一个字段名 files 接收多份文件
  files.forEach((file) => formData.append('files', file))
  // 可选：把整批资料绑定到某门课程，供检索时按课程过滤
  if (courseId) formData.append('course_id', courseId)
  return request({
    url: '/api/documents',
    method: 'post',
    data: formData,
    timeout: 120000
  })
}

export function previewDocumentApi(id) {
  return request({
    url: `/api/documents/${id}/preview`,
    method: 'get'
  })
}

export function getDocumentApi(id) {
  return request({
    url: `/api/documents/${id}`,
    method: 'get'
  })
}

export function reingestDocumentApi(id) {
  return request({
    url: `/api/documents/${id}/reingest`,
    method: 'post'
  })
}

export function deleteDocumentApi(id) {
  return request({
    url: `/api/documents/${id}`,
    method: 'delete'
  })
}
