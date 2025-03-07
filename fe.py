import streamlit as st
import requests

# URL của FastAPI backend
API_BASE_URL = "http://localhost:8002"

st.title("📄 Demo OCR")

# --- File Upload ---
st.header("📂 Upload File")
uploaded_file = st.file_uploader(
    "Choose file for uploading",
    type=[
        "pdf",
        "docx",
        "doc",
        "epub",
        "odt",
        "xlsx",
        "xls",
        "ods",
        "ppt",
        "pptx",
        "jpg",
        "jpeg",
        "png",
        "tiff",
    ],
)

if uploaded_file:
    st.write(f"**File selected:** {uploaded_file.name}")

    index_name = st.text_input(
        "Type index name of elastisearch (default: documents)", value="documents"
    )

    if st.button("🚀 Upload & Process & OCR file"):
        files = {"file": uploaded_file}
        params = {"index_name": index_name, "langs": "vi"}
        response = requests.post(
            f"{API_BASE_URL}/upload_file/", files=files, params=params
        )

        if response.status_code == 200:
            st.success(f"✅ {uploaded_file.name} was processed sucessful!")
        else:
            st.error(f"❌ Lỗi: {response.json()}")

# --- Search Query ---
st.header("🔍 Search in Elasticsearch")
query = st.text_input("Enter search content")

if st.button("🔎 Search"):
    if not query:
        st.warning("⚠️ Please enter query before searching!")
    else:
        params = {"query": query, "k": 1, "index_name": "documents"}
        response = requests.get(f"{API_BASE_URL}/search/", params=params)

        if response.status_code == 200:
            results = response.json()["results"]

            if results:
                st.success(f"✅ Find {len(results)} results with highest score:")
                for result in results:
                    st.write(f"📖 **File:** {result['file_name']}")
                    st.write(f"📝 **Text:** {result['text']}")
                    st.markdown("---")
            else:
                st.info("🔍 No matching results found.")
        else:
            st.error(f"❌ Lỗi: {response.json()}")

# --- Delete Index ---
st.header("🗑️ Delete Index in Elasticsearch")
delete_index_name = st.text_input("Enter index name to delete", value="documents")

if st.button("🗑️ Delete Index"):
    if delete_index_name:
        response = requests.delete(
            f"{API_BASE_URL}/delete_index/", params={"index_name": delete_index_name}
        )

        if response.status_code == 200:
            st.success(f"✅ Index `{delete_index_name}` has been successfully deleted!")
        else:
            st.error(f"❌ Error: {response.json()}")
    else:
        st.warning("⚠️ Please enter an index name before deleting.")

# --- Tùy chọn hiển thị kết quả OCR ---
if st.checkbox("📸 Hiển thị kết quả OCR?"):
    st.write("🛠 Tính năng này cần API riêng để lấy dữ liệu OCR từ Elasticsearch.")
