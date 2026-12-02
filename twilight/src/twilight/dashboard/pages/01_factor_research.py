"""因子研究页面：IC分布、分组收益。"""

import streamlit as st

st.title("因子研究")
st.markdown("---")

st.info("选择因子查看 IC 分析、分组收益、统计检验结果。")

factor_name = st.text_input("因子名称", value="MOM_20")

if st.button("运行 IC 分析"):
    st.warning("TODO: 接入实际因子计算和 IC 分析")
