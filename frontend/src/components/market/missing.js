// 自選股裡、選股表沒有的那幾檔（照自選的順序）。選股表還沒載入時回空的：還不知道，不能說沒有數字
export const missingIds = (ids, byId) => (byId ? ids.filter((id) => !byId.has(id)) : []);
