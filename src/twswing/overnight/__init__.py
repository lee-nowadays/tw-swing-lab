"""隔日沖紙上記錄的計算（規則見 docs/overnight.md）：features 算特徵、model 用凍結的模型預測、book 算賣出和過不過關。

只用 numpy、pandas；不連網、不碰資料庫（那些在 twswing.web.overnight）。"""
