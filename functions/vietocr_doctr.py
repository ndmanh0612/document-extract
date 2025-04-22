#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
File: vietocr_infer_doctr_multithread.py

Mô hình VietOCR được khởi tạo giống gốc (sử dụng build_model, download_weights)
nhưng phần inference được tối ưu theo tinh thần của Doctr:
- Tiền xử lý từng ảnh riêng qua process_input
- Sử dụng đa luồng (multi-threading) để xử lý tiền xử lý ảnh song song
- Padding các ảnh theo batch để cùng kích thước (theo chiều width)
- Gom các ảnh vào một batch để suy luận đồng thời nhằm tăng tốc tối đa.
"""

import os
import torch
import numpy as np
import concurrent.futures
from vietocr.tool.config import Cfg
from vietocr.tool.utils import download_weights
from vietocr.tool.translate import build_model, translate, translate_beam_search, process_input


class VietOCRPreProcessor:
    """
    Lớp tiền xử lý ảnh theo tinh thần của Doctr, bổ sung đa luồng:
      - Sử dụng process_input của VietOCR để resize và normalize từng ảnh.
      - Dùng đa luồng để xử lý các ảnh song song nhằm giảm thời gian tiền xử lý.
      - Padding các ảnh đã xử lý về cùng chiều width lớn nhất trong batch,
        rồi stack lại thành tensor có shape (batch_size, C, H, max_width).
    """
    def __init__(self, image_height, image_min_width, image_max_width, num_workers=4):
        self.image_height = image_height
        self.image_min_width = image_min_width
        self.image_max_width = image_max_width
        self.num_workers = num_workers  # Số luồng để xử lý song song

    def sample_transform(self, img):
        """
        Tiền xử lý một ảnh duy nhất.
        
        Args:
            img (np.ndarray hoặc PIL.Image): ảnh đầu vào
        
        Returns:
            torch.Tensor: tensor có shape (1, C, H, W)
        """
        return process_input(img, self.image_height, self.image_min_width, self.image_max_width)

    def pad_and_batch(self, tensors):
        """
        Padding các tensor theo chiều width về độ rộng max của batch,
        rồi stack lại thành tensor batch.
        
        Args:
            tensors (list[torch.Tensor]): danh sách tensor với shape (1, C, H, W)
        
        Returns:
            torch.Tensor: batch tensor có shape (batch_size, C, H, max_width)
        """
        widths = [tensor.shape[-1] for tensor in tensors]
        max_width = max(widths)
        padded_tensors = []
        for tensor in tensors:
            pad_width = max_width - tensor.shape[-1]
            if pad_width > 0:
                # pad cho chiều cuối (width): (left, right)
                pad = (0, pad_width)
                padded_tensor = torch.nn.functional.pad(tensor, pad=pad, mode='constant', value=0)
            else:
                padded_tensor = tensor
            padded_tensors.append(padded_tensor)
        return torch.cat(padded_tensors, dim=0)

    def __call__(self, imgs):
        """
        Tiền xử lý một danh sách ảnh, sử dụng đa luồng để tăng tốc,
        sau đó gom thành batch tensor.
        
        Args:
            imgs (list): danh sách ảnh (np.ndarray hoặc PIL.Image)
        
        Returns:
            torch.Tensor: batch tensor có shape (batch_size, C, H, max_width)
        """
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.num_workers) as executor:
            processed = list(executor.map(self.sample_transform, imgs))
        batch_tensor = self.pad_and_batch(processed)
        return batch_tensor


class VietOCRDoctrPredictor:
    def __init__(self, config):
        """
        Khởi tạo model theo cách của VietOCR gốc:
          - Dùng build_model để xây dựng model và từ điển (vocabulary).
          - Tải trọng số từ file hoặc URL.
        """
        self.device = config.get("device", "cuda" if torch.cuda.is_available() else "cpu")
        self.config = config

        # Xây dựng model và vocabulary
        self.model, self.vocab = build_model(config)
        weights = config["weights"]
        if weights.startswith("http"):
            weights = download_weights(weights)
        state_dict = torch.load(weights, map_location=torch.device(self.device))
        self.model.load_state_dict(state_dict)
        self.model.to(self.device)
        self.model.eval()

        self.beamsearch = config.get("predictor", {}).get("beamsearch", False)
        dataset_conf = config.get("dataset", {})
        # Sử dụng số lượng worker phù hợp (có thể điều chỉnh dựa trên số lõi CPU)
        self.preprocessor = VietOCRPreProcessor(
            image_height=dataset_conf.get("image_height", 32),
            image_min_width=dataset_conf.get("image_min_width", 100),
            image_max_width=dataset_conf.get("image_max_width", 512),
            num_workers=4
        )

    def predict_batch(self, imgs, return_prob=False):
        """
        Suy luận theo batch:
         - Dùng đa luồng để tiền xử lý ảnh, sau đó padding và gom thành batch tensor.
         - Suy luận toàn bộ batch cùng lúc trên GPU.
         - Giải mã kết quả dự đoán và trả về chuỗi (và xác suất nếu yêu cầu).
        
        Args:
            imgs (list): danh sách ảnh (np.ndarray hoặc PIL.Image)
            return_prob (bool): nếu True, trả về thêm xác suất của dự đoán
        
        Returns:
            list[str] hoặc tuple(list[str], list[float])
        """
        # Tiền xử lý song song và gom ảnh thành batch tensor
        batch_tensor = self.preprocessor(imgs).to(self.device)
        with torch.no_grad():
            if self.beamsearch:
                sents = []
                probs = []
                for i in range(batch_tensor.shape[0]):
                    img_tensor = batch_tensor[i].unsqueeze(0)
                    sent = translate_beam_search(img_tensor, self.model)
                    sents.append(sent)
                    probs.append(None)
            else:
                s, prob = translate(batch_tensor, self.model)
                s = s.tolist()
                prob = prob.tolist() if prob is not None else None
                sents = self.vocab.batch_decode(s)
                probs = prob

        if return_prob:
            return sents, probs
        return sents

    def __call__(self, imgs, return_prob=False):
        return self.predict_batch(imgs, return_prob=return_prob)


