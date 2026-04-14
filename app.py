import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import re
import warnings

warnings.filterwarnings('ignore')
pd.options.mode.chained_assignment = None

st.set_page_config(page_title="Tradovate Pro | Direction-Aware Grouping", layout="wide")

# ==========================================
# 🛠️ دوال المعالجة (مصححة جذرياً للـ Long/Short)
# ==========================================
def clean_pnl(val):
    val = str(val).strip()
    if not val: return 0.0
    val = val.replace('$', '').replace(',', '').replace('(', '-').replace(')', '')
    return float(val)

def parse_duration(dur_str):
    if pd.isna(dur_str): return 0.0
    m = re.search(r'(?:(\d+)h)?\s*(?:(\d+)min)?\s*(?:(\d+)sec)?', str(dur_str))
    if not m: return 0.0
    h, mi, s = int(m.group(1) or 0), int(m.group(2) or 0), int(m.group(3) or 0)
    return round(h*60 + mi + s/60, 2)

def classify_session(dt):
    if pd.isna(dt): return 'Unknown'
    t = dt.hour + dt.minute/60
    if 9.5 <= t < 16.0: return 'NY Regular (9:30-16:00)'
    if 6.0 <= t < 9.5: return 'NY Pre-Market (6:00-9:30)'
    if 16.0 <= t < 20.0: return 'NY After-Hours (16:00-20:00)'
    if 3.0 <= t < 6.0: return 'London (3:00-6:00)'
    return 'Asian/Overnight (20:00-3:00)'

@st.cache_data
def load_and_merge():
    try:
        w = pd.read_csv('data/wins.csv'); l = pd.read_csv('data/losses.csv')
        w['period'] = 'Golden'; l['period'] = 'Bad'
        raw = pd.concat([w, l], ignore_index=True)
    except Exception as e:
        st.error(f"❌ خطأ في قراءة الملفات: {e}")
        st.stop()

    raw['pnl_clean'] = raw['pnl'].apply(clean_pnl)
    raw['duration_min'] = raw['duration'].apply(parse_duration)

    # 🔑 1. تحديد الاتجاه لكل سطر خام
    raw['direction'] = np.where(raw['buyPrice'] < raw['sellPrice'], 'Long', 'Short')

    # 🔑 2. استخراج وقت الدخول الصحيح ديناميكياً
    # Long -> الدخول = boughtTimestamp | Short -> الدخول = soldTimestamp
    raw['entry_ts'] = np.where(raw['direction'] == 'Long', raw['boughtTimestamp'], raw['soldTimestamp'])

    # 🔑 3. التجميع على مستوى الصفقة الحقيقية بناءً على وقت الدخول الفعلي
    trades = raw.groupby(['symbol', 'entry_ts']).agg(
        period=('period', 'first'),
        direction=('direction', 'first'),
        qty=('qty', 'sum'),
        pnl_clean=('pnl_clean', 'sum'),
        duration_min=('duration_min', 'max'), # أطول مدة تعكس عمر الصفقة كاملاً
        fill_count=('buyFillId', 'size'),
        buyPrice=('buyPrice', 'first'),
        sellPrice=('sellPrice', 'first')
    ).reset_index()

    # 🌍 4. تحويل وقت الدخول لنيويورك (يتعامل تلقائياً مع EST/EDT حسب التاريخ)
    trades['ny_entry_time'] = pd.to_datetime(trades['entry_ts'].str.strip(), format='%m/%d/%Y %H:%M:%S')
    trades['ny_entry_time'] = trades['ny_entry_time'].dt.tz_localize('Asia/Kuwait').dt.tz_convert('America/New_York')

    trades['date'] = trades['ny_entry_time'].dt.date
    trades['hour'] = trades['ny_entry_time'].dt.hour
    trades['session'] = trades['ny_entry_time'].apply(classify_session)

    return raw, trades

# ==========================================
# 🖥️ واجهة التطبيق
# ==========================================
raw_df, df = load_and_merge()

st.title("📊 Tradovate Pro Dashboard | Direction-Aware Entry Grouping")
c1, c2, c3 = st.columns(3)
c1.metric("📄 سجلات خام", f"{len(raw_df):,}")
c2.metric("✅ صفقات حقيقية (بعد دمج الدخول الصحيح)", f"{len(df):,}")
c3.metric("⚖️ Long vs Short", f"{(df['direction']=='Long').sum()} / {(df['direction']=='Short').sum()}")

# 🎛️ الفلاتر
st.sidebar.header("🔍 فلاتر التحليل")
periods = st.sidebar.multiselect("📅 الفترة", df['period'].unique(), default=df['period'].unique())
directions = st.sidebar.multiselect("📈 الاتجاه", df['direction'].unique(), default=df['direction'].unique())
assets = st.sidebar.multiselect("💎 الرمز", df['symbol'].unique(), default=df['symbol'].unique())
sessions = st.sidebar.multiselect("🕒 الجلسة (وقت الدخول NY)", df['session'].unique(), default=df['session'].unique())
date_range = st.sidebar.date_input("📆 النطاق الزمني", [df['date'].min(), df['date'].max()])

filtered = df[
    (df['period'].isin(periods)) &
    (df['direction'].isin(directions)) &
    (df['symbol'].isin(assets)) &
    (df['session'].isin(sessions)) &
    (df['date'] >= pd.Timestamp(date_range[0]).date()) &
    (df['date'] <= pd.Timestamp(date_range[1]).date())
]

if filtered.empty:
    st.warning("⚠️ لا توجد بيانات مطابقة. عدّل الفلاتر.")
    st.stop()

# 📊 KPIs
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("صفقات حقيقية", f"{len(filtered):,}")
k2.metric("صافي PnL", f"${filtered['pnl_clean'].sum():,.2f}", delta=f"${filtered['pnl_clean'].mean():.2f}/صفقة")
k3.metric("متوسط العقود", f"{filtered['qty'].mean():.1f}")
k4.metric("أقصى عقد/صفقة", int(filtered['qty'].max()))
k5.metric("متوسط مدة الدخول", f"{filtered['duration_min'].mean():.1f} دقيقة")

tab1, tab2, tab3, tab4 = st.tabs(["🌍 الجلسات والوقت", "📊 العقود والاتجاه", "📉 منحنى الأداء", "🧠 تحليل الأخطاء الذكي"])

with tab1:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("توزيع الربح حسب جلسة الدخول (نيويورك)")
        fig1 = px.bar(filtered.groupby(['session','period'])['pnl_clean'].sum().unstack(fill_value=0), 
                      barmode='group', template='plotly_dark')
        fig1.update_layout(xaxis_tickangle=-45, title="PnL حسب وقت الدخول")
        st.plotly_chart(fig1, use_container_width=True)
    with col2:
        st.subheader("كثافة الدخول بالساعة (NY)")
        fig2 = px.histogram(filtered, x='hour', color='period', nbins=24, template='plotly_dark', title="ساعات ذروة الدخول")
        st.plotly_chart(fig2, use_container_width=True)

with tab2:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("تشتت حجم العقود حسب الرمز")
        fig3 = px.box(filtered, x='symbol', y='qty', color='period', points='outliers', template='plotly_dark')
        st.plotly_chart(fig3, use_container_width=True)
    with col2:
        st.subheader("Long vs Short")
        fig4 = px.pie(filtered['direction'].value_counts().reset_index(), values='count', names='direction', template='plotly_dark')
        st.plotly_chart(fig4, use_container_width=True)

with tab3:
    st.subheader("منحنى الربح التراكمي")
    cum = filtered.sort_values('ny_entry_time').copy()
    cum['cum_pnl'] = cum['pnl_clean'].cumsum()
    fig5 = px.line(cum, x='ny_entry_time', y='cum_pnl', color='period', markers=True, template='plotly_dark')
    st.plotly_chart(fig5, use_container_width=True)
    
    st.subheader("المدة ↔ الربح ↔ حجم العقد")
    fig6 = px.scatter(filtered, x='duration_min', y='pnl_clean', color='direction', size='qty', 
                      hover_data=['symbol','session','period'], template='plotly_dark')
    st.plotly_chart(fig6, use_container_width=True)

with tab4:
    st.subheader("🧠 Auto-Insights (كشف الأنماط الخفية)")
    insights = []
    avg_q_g, avg_q_b = df[df['period']=='Golden']['qty'].mean(), df[df['period']=='Bad']['qty'].mean()
    insights.append(f"📏 **إدارة الحجم**: متوسط العقود في الذهبية `{avg_q_g:.2f}` مقابل `{avg_q_b:.2f}` في السيئة. {'⚠️ تضخيم واضح (Revenge Sizing)' if avg_q_b > avg_q_g*1.2 else '✅ حجم ثابت ومنضبط'}")
    
    sess_perf = df.groupby(['session','period'])['pnl_clean'].sum().unstack()
    if 'Bad' in sess_perf.columns:
        worst_s = sess_perf['Bad'].idxmin()
        insights.append(f"🕒 **أسوأ جلسة دخول**: `{worst_s}` بخسارة `${sess_perf['Bad'].min():,.2f}`. تجنب الدخول فيها أو قلّل الحجم 50%.")
        
    dir_perf = df.groupby('direction')['pnl_clean'].sum()
    insights.append(f"📉 **الاتجاه الخاسر**: `{dir_perf.idxmin()}` بصافي `${dir_perf.min():,.2f}`. راجع قواعد الدخول والعكس.")
    
    avg_dur_b, avg_dur_g = df[df['period']=='Bad']['duration_min'].mean(), df[df['period']=='Golden']['duration_min'].mean()
    insights.append(f"⏱️ **سلوك الوقت**: متوسط مدة الخاسرة `{avg_dur_b:.1f}د` مقابل `{avg_dur_g:.1f}د` للرابحة. {'⚠️ Hope Trading (ترك الخسارة مفتوحة)' if avg_dur_b > avg_dur_g*1.3 else '✅ قطع سريع ومنضبط'}")
    
    for ins in insights: st.markdown(ins)
    st.info("💡 استخدم الفلاتر لعزل: `Period=Bad + Session=NY Regular + Direction=Short` لمقارنة سلوكك الدقيق مع الفترة الذهبية بنفس ظروف الدخول.")

st.subheader("📋 جدول الصفقات المفلتر (مستوى Trade-Level | وقت الدخول لنيويورك)")
st.dataframe(
    filtered[['ny_entry_time', 'symbol', 'direction', 'qty', 'pnl_clean', 'session', 'period', 'duration_min', 'fill_count']],
    use_container_width=True,
    column_config={
        "ny_entry_time": st.column_config.DatetimeColumn("وقت الدخول (نيويورك)", format="MM/DD HH:mm"),
        "pnl_clean": st.column_config.NumberColumn("PnL ($)", format="$%.2f"),
        "duration_min": st.column_config.NumberColumn("المدة (د)", format="%.1f"),
        "fill_count": st.column_config.NumberColumn("خروجات جزئية", format="%d")
    }
)