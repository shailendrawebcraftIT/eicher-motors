import api from './client';

const uploadDrawing = (file, { onUploadProgress } = {}) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post('/drawing/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress,
  });
};

const getDrawing = (id) => api.get(`/drawing/${id}`);

const getValidation = (id) => api.get(`/drawing/${id}/validation`);

export const drawingApi = {
  uploadDrawing,
  getDrawing,
  getValidation,
};
