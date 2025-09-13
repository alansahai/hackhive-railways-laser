from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import pandas as pd
import segno
import os
from datetime import datetime
import uuid
import io

# --- Initialization and Configuration ---
app = Flask(__name__)
CORS(app)  # Enable Cross-Origin Resource Sharing

# Define the folder to save generated QR codes
QR_OUTPUT_FOLDER = 'qr_codes'
if not os.path.exists(QR_OUTPUT_FOLDER):
    os.makedirs(QR_OUTPUT_FOLDER)

# Define the path to the main CSV data file
CSV_FILEPATH = 'fittings.csv'
fittings_df = None

# --- Data Loading ---
def load_data():
    """Loads or reloads the fitting data from the CSV file."""
    global fittings_df
    try:
        fittings_df = pd.read_csv(CSV_FILEPATH)
        # Use QR_Code_ID as the index for quick lookups
        fittings_df.set_index('QR_Code_ID', inplace=True, drop=False)
        # Clean up health score column for calculations
        if 'Initial_Health_Score' in fittings_df.columns:
            fittings_df['Initial_Health_Score'] = fittings_df['Initial_Health_Score'].astype(str).str.replace('%', '').astype(float)
        print("Dataset loaded and prepared successfully.")
    except FileNotFoundError:
        print(f"FATAL: The file '{CSV_FILEPATH}' was not found.")
        # Create an empty DataFrame so the app doesn't crash
        fittings_df = pd.DataFrame()
    except Exception as e:
        print(f"FATAL: Error loading or processing CSV file: {e}")
        fittings_df = pd.DataFrame()

# --- Core QR Generation Logic ---
def generate_qr_for_fitting(qr_id, fitting_id):
    """Generates and saves a single QR code image."""
    try:
        if not qr_id or pd.isna(qr_id):
            print(f"Skipped {fitting_id}: QR_Code_ID is empty.")
            return None
            
        output_path = os.path.join(QR_OUTPUT_FOLDER, f'{fitting_id}.png')
        qrcode = segno.make(str(qr_id), error='h')
        qrcode.save(output_path, scale=10, border=4)
        print(f"-> Generated QR for {fitting_id} with ID: {qr_id}")
        return output_path
    except Exception as e:
        print(f"Could not generate QR for {fitting_id}. Error: {e}")
        return None

# --- API Endpoints ---

@app.route('/api/generate_from_csv', methods=['POST'])
def generate_from_csv():
    """
    Generates QR codes from an uploaded CSV file.
    The CSV must contain 'Fitting_ID' and 'QR_Code_ID' columns.
    """
    if 'file' not in request.files:
        return jsonify({"success": False, "message": "No file part in the request."}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({"success": False, "message": "No file selected."}), 400

    try:
        upload_df = pd.read_csv(file)
        if 'Fitting_ID' not in upload_df.columns or 'QR_Code_ID' not in upload_df.columns:
            return jsonify({"success": False, "message": "CSV must contain 'Fitting_ID' and 'QR_Code_ID' columns."}), 400
        
        generated_count = 0
        for _, row in upload_df.iterrows():
            qr_id = row['QR_Code_ID']
            fitting_id = row['Fitting_ID']
            if generate_qr_for_fitting(qr_id, fitting_id):
                generated_count += 1
                
        return jsonify({
            "success": True, 
            "message": f"Generated {generated_count} QR codes in '{QR_OUTPUT_FOLDER}' folder."
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"An error occurred: {e}"}), 500

@app.route('/api/add_fitting', methods=['POST'])
def add_fitting_manually():
    """
    Adds a new fitting from user data, updates the CSV, and generates a QR code.
    """
    global fittings_df
    data = request.json
    
    # Basic validation
    required_fields = ['Fitting_ID', 'Vendor_Name', 'Manufacturing_Date', 'Batch_Number']
    if not all(field in data for field in required_fields):
        return jsonify({"success": False, "message": f"Missing required fields. Please provide: {', '.join(required_fields)}"}), 400

    try:
        # Create a new record
        new_fitting = {col: data.get(col) for col in fittings_df.columns}
        new_fitting['QR_Code_ID'] = str(uuid.uuid4()).upper() # Generate a unique QR ID
        new_fitting['Last_Updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        # Use pd.concat to append the new record
        new_record_df = pd.DataFrame([new_fitting])
        fittings_df = pd.concat([fittings_df.reset_index(drop=True), new_record_df], ignore_index=True)

        # Resave the updated data to the CSV
        fittings_df.to_csv(CSV_FILEPATH, index=False)
        
        # Reload data to update the indexed DataFrame in memory
        load_data()

        # Generate the QR code for the new fitting
        generate_qr_for_fitting(new_fitting['QR_Code_ID'], new_fitting['Fitting_ID'])
        
        return jsonify({
            "success": True, 
            "message": "Fitting added and QR code generated successfully.",
            "new_fitting": new_fitting
        }), 201

    except Exception as e:
        return jsonify({"success": False, "message": f"An error occurred: {e}"}), 500

@app.route('/api/fitting/<string:qr_code_id>')
def get_fitting(qr_code_id):
    """Fetches all data for a single fitting based on its QR Code ID."""
    if fittings_df.empty:
        return jsonify({"success": False, "message": "Dataset not loaded."}), 500
    
    try:
        # Use .loc to find the record by its index (QR_Code_ID)
        fitting_series = fittings_df.loc[qr_code_id]
        
        # IMPORTANT FIX: Replace numpy.NaN with Python's None for proper JSON serialization
        fitting_series_cleaned = fitting_series.where(pd.notnull(fitting_series), None)
        
        fitting_data = fitting_series_cleaned.to_dict()
        return jsonify(fitting_data)
    except KeyError:
        return jsonify({"success": False, "message": "Fitting ID not found."}), 404
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/fitting/update/<string:qr_code_id>', methods=['POST'])
def update_fitting(qr_code_id):
    """Updates the Status and Location for a given fitting."""
    global fittings_df
    if qr_code_id in fittings_df.index:
        try:
            data = request.json
            fittings_df.loc[qr_code_id, 'Status'] = data.get('status', fittings_df.loc[qr_code_id, 'Status'])
            fittings_df.loc[qr_code_id, 'Location'] = data.get('location', fittings_df.loc[qr_code_id, 'Location'])
            fittings_df.loc[qr_code_id, 'Last_Updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

            # Save the changes back to the CSV file
            fittings_df.to_csv(CSV_FILEPATH, index=False)
            
            # No need to reload, as the in-memory dataframe is updated
            return jsonify({"success": True, "message": f"Fitting {qr_code_id} updated."})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 500
    else:
        return jsonify({"success": False, "message": "Fitting not found"}), 404

@app.route('/api/dashboard_data')
def get_dashboard_data():
    """Provides summarized data for the live dashboard."""
    if not fittings_df.empty:
        vendor_performance = fittings_df.groupby('Vendor_Name')['Initial_Health_Score'].mean().round(2).to_dict()
        status_counts = fittings_df['Status'].value_counts().to_dict()
        return jsonify({
            "vendor_health": vendor_performance,
            "status_overview": status_counts
        })
    else:
        return jsonify({"vendor_health": {}, "status_overview": {}})

# --- Web Page Serving ---
@app.route('/')
def serve_scanner_page():
    return send_from_directory('.', 'index.html')

@app.route('/dashboard')
def serve_dashboard_page():
    return send_from_directory('.', 'dashboard.html')

# --- Main Execution ---
if __name__ == '__main__':
    load_data() # Load data on startup
    app.run(debug=True, port=5001)