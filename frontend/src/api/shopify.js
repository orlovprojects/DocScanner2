import { api } from "./endpoints";

// Programėlės puslapis Shopify App Store. Kol tuščia, įdiegimo mygtukas nerodomas
export const SHOPIFY_APP_URL = "";

const store = (id) => `/shopify/stores/${id}/`;
const data = (promise) => promise.then((r) => r.data);

export const shopifyApi = {
  link: (body) => data(api.post("/shopify/link/", body)),
  stores: () => data(api.get("/shopify/stores/")),
  etsyStores: () => data(api.get("/shopify/stores/", { params: { platform: "etsy" } })),
  etsyCreate: (body) => data(api.post("/shopify/etsy/", body)),
  etsyUpload: (id, files) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return data(api.post(`${store(id)}upload/`, form, { headers: { "Content-Type": "multipart/form-data" } }));
  },
  wooStores: () => data(api.get("/shopify/stores/", { params: { platform: "woo" } })),
  wooConnect: (body) => data(api.post("/shopify/woo/connect/", body)),
  wooFinish: (token) => data(api.post("/shopify/woo/finish/", { token })),
  update: (id, body) => data(api.patch(store(id), body)),
  unlink: (id) => data(api.delete(store(id))),
  preview: (id, params, signal) => data(api.get(`${store(id)}preview/`, { params, signal })),
  recalcPreview: (id, params, signal) => data(api.get(`${store(id)}recalc-preview/`, { params, signal })),
  sync: (id, body) => data(api.post(`${store(id)}sync/`, body)),
  syncStatus: (id, syncId) => data(api.get(`${store(id)}sync/${syncId}/`)),
  syncs: (id, offset) => data(api.get(`${store(id)}syncs/`, { params: { offset } })),
  documents: (id, params) => data(api.get(`${store(id)}documents/`, { params })),
  skip: (id, docId) => data(api.post(`${store(id)}documents/${docId}/skip/`)),
  series: () => data(api.get("/invoicing/series/")),
};

export const shopifyError = (e, fallback = "Nepavyko. Bandykite dar kartą") => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : fallback;
};
